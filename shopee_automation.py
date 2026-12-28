#!/usr/bin/env python3
"""
Automação Shopee 24h — Achou & Comprou.

Busca ofertas na Open API de Afiliados da Shopee Brasil, aplica a estratégia
interna de seleção (boa avaliação, preço atrativo, comissão, vendas moderadas
e recência/queda de preço), salva histórico em SQLite e exporta:

- ofertas.json          -> arquivo PÚBLICO consumido pelo site (sem comissão/score)
- ofertas-interno.json  -> arquivo INTERNO (score, comissão, links por canal)

Somente biblioteca padrão do Python. As credenciais são lidas de variáveis
de ambiente (SHOPEE_AFFILIATE_APP_ID / SHOPEE_AFFILIATE_APP_SECRET), que no
servidor devem vir do arquivo .env local — nunca do código-fonte.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import math
import os
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

ENDPOINT = "https://open-api.affiliate.shopee.com.br/graphql"

DEFAULT_KEYWORDS = [
    "organizador cozinha",
    "utilidades domesticas",
    "organizador banheiro",
    "potes hermeticos",
    "limpeza casa",
    "organizacao closet",
    "utensilios cozinha",
    "decoracao casa",
]

PRODUCT_FIELDS = (
    "itemId shopId productName imageUrl priceMin priceMax shopName "
    "productLink offerLink commissionRate sales ratingStar"
)

log = logging.getLogger("achou-comprou")


# --------------------------------------------------------------------------- #
# Configuração
# --------------------------------------------------------------------------- #
@dataclass
class Config:
    app_id: str = ""
    app_secret: str = ""
    keywords: list[str] = field(default_factory=lambda: list(DEFAULT_KEYWORDS))
    min_rating: float = 4.7
    min_price: float = 15.0
    max_price: float = 200.0
    min_sales: int = 30
    max_sales: int = 5000          # acima disso tratamos como saturado
    min_commission_rate: float = 0.05
    limit_per_keyword: int = 20
    pages_per_keyword: int = 2
    max_offers: int = 60
    interval_seconds: int = 3600   # modo loop: 1h por padrão
    db_path: str = "data/historico.sqlite3"
    public_output: str = "output/ofertas.json"
    internal_output: str = "output/ofertas-interno.json"
    generate_short_links: bool = False
    channels: dict[str, str] = field(
        default_factory=lambda: {
            "site": "site",
            "whatsapp": "whatsapp",
            "instagram": "instagram",
        }
    )
    request_timeout: int = 30
    max_retries: int = 3

    @classmethod
    def from_env(cls, env: Optional[dict[str, str]] = None) -> "Config":
        env = dict(os.environ if env is None else env)

        def _float(name: str, default: float) -> float:
            try:
                return float(env[name])
            except (KeyError, ValueError):
                return default

        def _int(name: str, default: int) -> int:
            try:
                return int(env[name])
            except (KeyError, ValueError):
                return default

        keywords = [
            k.strip()
            for k in env.get("KEYWORDS", "").split(",")
            if k.strip()
        ] or list(DEFAULT_KEYWORDS)

        return cls(
            app_id=env.get("SHOPEE_AFFILIATE_APP_ID", "").strip(),
            app_secret=env.get("SHOPEE_AFFILIATE_APP_SECRET", "").strip(),
            keywords=keywords,
            min_rating=_float("MIN_RATING", 4.7),
            min_price=_float("MIN_PRICE", 15.0),
            max_price=_float("MAX_PRICE", 200.0),
            min_sales=_int("MIN_SALES", 30),
            max_sales=_int("MAX_SALES", 5000),
            min_commission_rate=_float("MIN_COMMISSION_RATE", 0.05),
            limit_per_keyword=_int("LIMIT_PER_KEYWORD", 20),
            pages_per_keyword=_int("PAGES_PER_KEYWORD", 2),
            max_offers=_int("MAX_OFFERS", 60),
            interval_seconds=_int("INTERVAL_SECONDS", 3600),
            db_path=env.get("DB_PATH", "data/historico.sqlite3"),
            public_output=env.get("PUBLIC_OUTPUT", "output/ofertas.json"),
            internal_output=env.get("INTERNAL_OUTPUT", "output/ofertas-interno.json"),
            generate_short_links=env.get("GENERATE_SHORT_LINKS", "false").lower()
            in ("1", "true", "sim", "yes"),
            request_timeout=_int("REQUEST_TIMEOUT", 30),
            max_retries=_int("MAX_RETRIES", 3),
        )


def load_dotenv(path: str = ".env") -> None:
    """Carrega um .env simples (CHAVE=valor) sem sobrescrever o ambiente."""
    p = Path(path)
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


# --------------------------------------------------------------------------- #
# Cliente GraphQL assinado
# --------------------------------------------------------------------------- #
def sign_request(app_id: str, secret: str, payload: str, timestamp: int) -> str:
    """Assinatura da Shopee: sha256(AppID + Timestamp + Payload + Secret)."""
    raw = f"{app_id}{timestamp}{payload}{secret}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def build_payload(query: str) -> str:
    return json.dumps({"query": query}, separators=(",", ":"), ensure_ascii=False)


class ShopeeClient:
    def __init__(
        self,
        config: Config,
        opener: Optional[Callable[..., Any]] = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.config = config
        self._opener = opener or urllib.request.urlopen
        self._sleep = sleep

    def _post_once(self, payload: str) -> dict[str, Any]:
        ts = int(time.time())
        signature = sign_request(
            self.config.app_id, self.config.app_secret, payload, ts
        )
        request = urllib.request.Request(
            ENDPOINT,
            data=payload.encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": (
                    f"SHA256 Credential={self.config.app_id}, "
                    f"Signature={signature}, Timestamp={ts}"
                ),
            },
            method="POST",
        )
        with self._opener(request, timeout=self.config.request_timeout) as resp:
            body = resp.read().decode("utf-8")
        return json.loads(body)

    def graphql(self, query: str) -> dict[str, Any]:
        """POST GraphQL com retries e backoff exponencial."""
        payload = build_payload(query)
        last_error: Optional[Exception] = None
        for attempt in range(1, self.config.max_retries + 1):
            try:
                data = self._post_once(payload)
                errors = data.get("errors")
                if errors:
                    raise RuntimeError(f"GraphQL errors: {errors}")
                return data
            except Exception as exc:  # timeout, HTTP, GraphQL, JSON
                last_error = exc
                wait = min(2 ** attempt, 30)
                log.warning(
                    "Tentativa %d/%d falhou (%s). Aguardando %ds...",
                    attempt, self.config.max_retries, exc, wait,
                )
                if attempt < self.config.max_retries:
                    self._sleep(wait)
        raise RuntimeError(f"Falha após {self.config.max_retries} tentativas") from last_error

    # -- consultas -------------------------------------------------------- #
    def product_offers(
        self,
        keyword: Optional[str] = None,
        page: int = 1,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        args = [f"page: {page}", f"limit: {limit}"]
        if keyword:
            args.insert(0, f"keyword: {json.dumps(keyword, ensure_ascii=False)}")
        query = (
            "query { productOfferV2(" + ", ".join(args) + ") { "
            f"nodes {{ {PRODUCT_FIELDS} }} "
            "pageInfo { page limit hasNextPage } } }"
        )
        data = self.graphql(query)
        nodes = (
            ((data.get("data") or {}).get("productOfferV2") or {}).get("nodes")
            or []
        )
        return list(nodes)

    def search_keyword_with_fallback(
        self, keyword: str, page: int, limit: int
    ) -> list[dict[str, Any]]:
        """Busca por palavra-chave; se falhar, cai para a busca geral."""
        try:
            return self.product_offers(keyword=keyword, page=page, limit=limit)
        except Exception as exc:
            log.warning(
                "Busca por %r falhou (%s); usando busca geral como fallback.",
                keyword, exc,
            )
            return self.product_offers(keyword=None, page=page, limit=limit)

    def generate_short_link(self, origin_url: str, sub_ids: list[str]) -> Optional[str]:
        """Mutation generateShortLink (usada só atrás de flag)."""
        sub = ", ".join(json.dumps(s) for s in sub_ids)
        query = (
            "mutation { generateShortLink(input: {"
            f"originUrl: {json.dumps(origin_url)}, subIds: [{sub}]"
            "}) { shortLink } }"
        )
        try:
            data = self.graphql(query)
            return (
                ((data.get("data") or {}).get("generateShortLink") or {})
                .get("shortLink")
            )
        except Exception as exc:
            log.warning("generateShortLink falhou (%s); mantendo offerLink.", exc)
            return None


# --------------------------------------------------------------------------- #
# Normalização, filtros e score interno
# --------------------------------------------------------------------------- #
def _to_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _to_int(value: Any, default: int = 0) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


@dataclass
class Offer:
    item_id: int
    shop_id: int
    name: str
    image_url: str
    price: float
    price_max: float
    shop_name: str
    product_link: str
    offer_link: str
    commission_rate: float
    sales: int
    rating: float
    keyword: str = ""
    discount_rate: float = 0.0   # quando a API/mock fornecer
    score: float = 0.0
    is_new: bool = False
    price_drop_pct: float = 0.0
    channel_links: dict[str, str] = field(default_factory=dict)

    @property
    def key(self) -> tuple[int, int]:
        return (self.item_id, self.shop_id)


def normalize(node: dict[str, Any], keyword: str = "") -> Optional[Offer]:
    item_id = _to_int(node.get("itemId"))
    shop_id = _to_int(node.get("shopId"))
    if not item_id or not node.get("productName"):
        return None
    return Offer(
        item_id=item_id,
        shop_id=shop_id,
        name=str(node["productName"]).strip(),
        image_url=str(node.get("imageUrl") or ""),
        price=_to_float(node.get("priceMin")),
        price_max=_to_float(node.get("priceMax")),
        shop_name=str(node.get("shopName") or ""),
        product_link=str(node.get("productLink") or ""),
        offer_link=str(node.get("offerLink") or ""),
        commission_rate=_to_float(node.get("commissionRate")),
        sales=_to_int(node.get("sales")),
        rating=_to_float(node.get("ratingStar")),
        keyword=keyword,
        discount_rate=_to_float(
            node.get("priceDiscountRate", node.get("discountRate", 0))
        ),
    )


def passes_filters(offer: Offer, config: Config) -> bool:
    return (
        offer.rating >= config.min_rating
        and config.min_price <= offer.price <= config.max_price
        and config.min_sales <= offer.sales <= config.max_sales
        and offer.commission_rate >= config.min_commission_rate
        and bool(offer.offer_link)
        and bool(offer.image_url)
    )


def sales_score(sales: int) -> float:
    """
    Vendas moderadas pontuam mais: demanda comprovada sem saturação.
    Pico em torno de 300–1.000 vendas; penaliza volumes altíssimos.
    Retorna 0–15.
    """
    if sales <= 0:
        return 0.0
    # curva logarítmica com pico ~700
    value = 15.0 * math.exp(-((math.log10(sales) - math.log10(700)) ** 2) / 1.2)
    if sales > 5000:
        value *= 0.35
    elif sales > 2000:
        value *= 0.65
    return round(max(0.0, min(15.0, value)), 2)


def compute_score(offer: Offer) -> float:
    """Score interno 0–100. Nunca vai para o JSON público."""
    commission_pts = min(offer.commission_rate / 0.30, 1.0) * 30.0   # até 30
    rating_pts = max(0.0, min((offer.rating - 4.0) / 1.0, 1.0)) * 20.0  # até 20
    discount_pts = min(max(offer.discount_rate, 0.0) / 60.0, 1.0) * 15.0  # até 15
    sales_pts = sales_score(offer.sales)                              # até 15
    # preço na faixa de impulso (R$ 20–150) pontua melhor
    if 20 <= offer.price <= 150:
        price_pts = 10.0
    elif 15 <= offer.price < 20 or 150 < offer.price <= 200:
        price_pts = 6.0
    else:
        price_pts = 2.0
    recency_pts = 0.0
    if offer.is_new:
        recency_pts += 5.0
    if offer.price_drop_pct >= 10:
        recency_pts += 5.0
    elif offer.price_drop_pct >= 5:
        recency_pts += 3.0
    total = (
        commission_pts + rating_pts + discount_pts + sales_pts
        + price_pts + recency_pts
    )
    return round(max(0.0, min(100.0, total)), 2)


def deduplicate(offers: Iterable[Offer]) -> list[Offer]:
    """Mantém uma oferta por (itemId, shopId), preferindo a de maior comissão."""
    best: dict[tuple[int, int], Offer] = {}
    for offer in offers:
        current = best.get(offer.key)
        if current is None or offer.commission_rate > current.commission_rate:
            best[offer.key] = offer
    return list(best.values())


# --------------------------------------------------------------------------- #
# Histórico em SQLite
# --------------------------------------------------------------------------- #
class History:
    def __init__(self, db_path: str) -> None:
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(db_path)
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS products (
                item_id INTEGER NOT NULL,
                shop_id INTEGER NOT NULL,
                name TEXT,
                first_seen TEXT NOT NULL,
                last_seen TEXT NOT NULL,
                last_price REAL,
                best_price REAL,
                PRIMARY KEY (item_id, shop_id)
            );
            CREATE TABLE IF NOT EXISTS price_history (
                item_id INTEGER NOT NULL,
                shop_id INTEGER NOT NULL,
                price REAL NOT NULL,
                seen_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                started_at TEXT NOT NULL,
                found INTEGER,
                exported INTEGER
            );
            """
        )
        self.conn.commit()

    def annotate_and_record(self, offers: list[Offer], now: Optional[str] = None) -> None:
        """Marca is_new / price_drop_pct comparando com o histórico e grava."""
        now = now or datetime.now(timezone.utc).isoformat()
        cur = self.conn.cursor()
        for offer in offers:
            row = cur.execute(
                "SELECT last_price FROM products WHERE item_id=? AND shop_id=?",
                offer.key,
            ).fetchone()
            if row is None:
                offer.is_new = True
                cur.execute(
                    "INSERT INTO products VALUES (?,?,?,?,?,?,?)",
                    (*offer.key, offer.name, now, now, offer.price, offer.price),
                )
            else:
                last_price = row[0] or offer.price
                if last_price > 0 and offer.price < last_price:
                    offer.price_drop_pct = round(
                        (last_price - offer.price) / last_price * 100, 2
                    )
                cur.execute(
                    "UPDATE products SET name=?, last_seen=?, last_price=?, "
                    "best_price=MIN(COALESCE(best_price, ?), ?) "
                    "WHERE item_id=? AND shop_id=?",
                    (offer.name, now, offer.price, offer.price, offer.price,
                     *offer.key),
                )
            cur.execute(
                "INSERT INTO price_history VALUES (?,?,?,?)",
                (*offer.key, offer.price, now),
            )
        self.conn.commit()

    def record_run(self, found: int, exported: int) -> None:
        self.conn.execute(
            "INSERT INTO runs (started_at, found, exported) VALUES (?,?,?)",
            (datetime.now(timezone.utc).isoformat(), found, exported),
        )
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()


# --------------------------------------------------------------------------- #
# Exportação
# --------------------------------------------------------------------------- #
def public_offer_dict(offer: Offer) -> dict[str, Any]:
    """Somente campos seguros para o cliente. Sem comissão, sem score."""
    return {
        "id": f"{offer.shop_id}-{offer.item_id}",
        "title": offer.name,
        "image": offer.image_url,
        "price": offer.price,
        "priceMax": offer.price_max,
        "store": "Shopee",
        "shopName": offer.shop_name,
        "rating": offer.rating,
        "sales": offer.sales,
        "discountRate": round(offer.discount_rate, 1) if offer.discount_rate else 0,
        "category": offer.keyword,
        "url": offer.channel_links.get("site") or offer.offer_link,
    }


def internal_offer_dict(offer: Offer) -> dict[str, Any]:
    data = public_offer_dict(offer)
    data.update(
        {
            "itemId": offer.item_id,
            "shopId": offer.shop_id,
            "commissionRate": offer.commission_rate,
            "estimatedCommission": round(offer.price * offer.commission_rate, 2),
            "score": offer.score,
            "isNew": offer.is_new,
            "priceDropPct": offer.price_drop_pct,
            "productLink": offer.product_link,
            "offerLink": offer.offer_link,
            "channelLinks": offer.channel_links,
        }
    )
    return data


def write_json(path: str, payload: dict[str, Any]) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    tmp.replace(p)  # escrita atômica: o site nunca lê arquivo pela metade


def export_offers(offers: list[Offer], config: Config) -> None:
    generated_at = datetime.now(timezone.utc).isoformat()
    write_json(
        config.public_output,
        {
            "generatedAt": generated_at,
            "store": "Shopee",
            "offers": [public_offer_dict(o) for o in offers],
        },
    )
    write_json(
        config.internal_output,
        {
            "generatedAt": generated_at,
            "note": "Arquivo interno: nao publicar. Contem comissao e score.",
            "offers": [internal_offer_dict(o) for o in offers],
        },
    )


# --------------------------------------------------------------------------- #
# Pipeline
# --------------------------------------------------------------------------- #
def collect_offers(client: ShopeeClient, config: Config) -> list[Offer]:
    collected: list[Offer] = []
    for keyword in config.keywords:
        for page in range(1, config.pages_per_keyword + 1):
            try:
                nodes = client.search_keyword_with_fallback(
                    keyword, page=page, limit=config.limit_per_keyword
                )
            except Exception as exc:
                log.error("Falha total na busca %r página %d: %s", keyword, page, exc)
                continue
            log.info("Palavra-chave %r página %d: %d produtos", keyword, page, len(nodes))
            for node in nodes:
                offer = normalize(node, keyword=keyword)
                if offer is not None:
                    collected.append(offer)
            if len(nodes) < config.limit_per_keyword:
                break
    return deduplicate(collected)


def attach_channel_links(
    client: ShopeeClient, offers: list[Offer], config: Config
) -> None:
    """Gera link curto com sub_id por canal (somente se a flag estiver ligada).

    O offerLink já vem atribuído ao afiliado; o link curto com sub_id serve
    para separar cliques/vendas por canal (site, WhatsApp, Instagram).
    """
    if not config.generate_short_links:
        return
    for offer in offers:
        origin = offer.product_link or offer.offer_link
        for channel, sub_id in config.channels.items():
            short = client.generate_short_link(origin, [sub_id])
            if short:
                offer.channel_links[channel] = short


def run_once(config: Config, client: Optional[ShopeeClient] = None) -> list[Offer]:
    if not config.app_id or not config.app_secret:
        raise SystemExit(
            "Defina SHOPEE_AFFILIATE_APP_ID e SHOPEE_AFFILIATE_APP_SECRET "
            "no ambiente ou no arquivo .env do servidor."
        )
    client = client or ShopeeClient(config)
    history = History(config.db_path)
    try:
        found = collect_offers(client, config)
        filtered = [o for o in found if passes_filters(o, config)]
        history.annotate_and_record(filtered)
        for offer in filtered:
            offer.score = compute_score(offer)
        filtered.sort(key=lambda o: o.score, reverse=True)
        selected = filtered[: config.max_offers]
        attach_channel_links(client, selected, config)
        export_offers(selected, config)
        history.record_run(found=len(found), exported=len(selected))
        log.info(
            "Encontrados %d, aprovados %d, exportados %d -> %s",
            len(found), len(filtered), len(selected), config.public_output,
        )
        return selected
    finally:
        history.close()


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Automação Shopee — Achou & Comprou")
    parser.add_argument("--once", action="store_true", help="Executa uma vez e sai (padrão)")
    parser.add_argument("--loop", action="store_true", help="Roda continuamente no intervalo configurado")
    parser.add_argument("--env", default=".env", help="Caminho do arquivo .env")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    load_dotenv(args.env)
    config = Config.from_env()

    if args.loop:
        log.info("Modo loop: intervalo de %ds", config.interval_seconds)
        while True:
            try:
                run_once(config)
            except Exception:
                log.exception("Erro na execução; tentando novamente no próximo ciclo")
            time.sleep(config.interval_seconds)
    else:
        run_once(config)
    return 0


if __name__ == "__main__":
    sys.exit(main())
