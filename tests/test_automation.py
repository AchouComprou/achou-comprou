"""Testes offline (sem rede, sem credenciais reais)."""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from shopee_automation import (  # noqa: E402
    Config,
    History,
    Offer,
    ShopeeClient,
    build_payload,
    compute_score,
    deduplicate,
    export_offers,
    normalize,
    passes_filters,
    public_offer_dict,
    sales_score,
    sign_request,
)

MOCK_NODES = [
    {
        "itemId": 111, "shopId": 222,
        "productName": "Potes Herméticos Vidro 370ml",
        "imageUrl": "https://example.com/potes.jpg",
        "priceMin": "28.9", "priceMax": "34.9",
        "shopName": "Loja Casa",
        "productLink": "https://shopee.com.br/product/222/111",
        "offerLink": "https://s.shopee.com.br/exemplo1",
        "commissionRate": "0.14", "sales": 121, "ratingStar": "4.9",
    },
    {
        "itemId": 333, "shopId": 444,
        "productName": "Produto Saturado Viral",
        "imageUrl": "https://example.com/viral.jpg",
        "priceMin": "49.9", "priceMax": "49.9",
        "shopName": "Loja Viral",
        "productLink": "https://shopee.com.br/product/444/333",
        "offerLink": "https://s.shopee.com.br/exemplo2",
        "commissionRate": "0.03", "sales": 25000, "ratingStar": "4.8",
    },
    {
        "itemId": 555, "shopId": 666,
        "productName": "Organizador de Cozinha",
        "imageUrl": "https://example.com/org.jpg",
        "priceMin": "59.9", "priceMax": "79.9",
        "shopName": "Utilidades BR",
        "productLink": "https://shopee.com.br/product/666/555",
        "offerLink": "https://s.shopee.com.br/exemplo3",
        "commissionRate": "0.20", "sales": 640, "ratingStar": "4.8",
        "priceDiscountRate": 40,
    },
]


def make_offer(**overrides):
    base = dict(
        item_id=1, shop_id=2, name="Produto", image_url="https://example.com/a.jpg",
        price=50.0, price_max=60.0, shop_name="Loja",
        product_link="https://shopee.com.br/product/2/1",
        offer_link="https://s.shopee.com.br/abc",
        commission_rate=0.15, sales=500, rating=4.9,
    )
    base.update(overrides)
    return Offer(**base)


class TestSignature(unittest.TestCase):
    def test_signature_matches_sha256_recipe(self):
        payload = build_payload("query { productOfferV2(page: 1, limit: 5) { nodes { itemId } } }")
        expected = hashlib.sha256(
            f"app123{1700000000}{payload}segredo-fake".encode()
        ).hexdigest()
        self.assertEqual(
            sign_request("app123", "segredo-fake", payload, 1700000000), expected
        )


class TestNormalizeAndFilters(unittest.TestCase):
    def setUp(self):
        self.config = Config()

    def test_normalize_mock_nodes(self):
        offers = [normalize(n, keyword="casa") for n in MOCK_NODES]
        self.assertEqual(len(offers), 3)
        self.assertEqual(offers[0].price, 28.9)
        self.assertEqual(offers[0].commission_rate, 0.14)

    def test_saturated_product_is_filtered_out(self):
        offers = [normalize(n) for n in MOCK_NODES]
        approved = [o for o in offers if passes_filters(o, self.config)]
        names = [o.name for o in approved]
        self.assertIn("Potes Herméticos Vidro 370ml", names)
        self.assertIn("Organizador de Cozinha", names)
        self.assertNotIn("Produto Saturado Viral", names)  # vendas e comissão fora da faixa

    def test_deduplicate_keeps_highest_commission(self):
        a = make_offer(commission_rate=0.08)
        b = make_offer(commission_rate=0.20)
        result = deduplicate([a, b])
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].commission_rate, 0.20)


class TestScore(unittest.TestCase):
    def test_moderate_sales_score_higher_than_saturated(self):
        self.assertGreater(sales_score(640), sales_score(25000))
        self.assertGreater(sales_score(640), sales_score(5))

    def test_better_offer_scores_higher(self):
        good = make_offer(commission_rate=0.25, rating=4.9, sales=640, discount_rate=40)
        weak = make_offer(commission_rate=0.05, rating=4.7, sales=40, price=190)
        self.assertGreater(compute_score(good), compute_score(weak))
        self.assertLessEqual(compute_score(good), 100)

    def test_new_and_price_drop_bonus(self):
        base = make_offer()
        boosted = make_offer(is_new=True, price_drop_pct=15)
        self.assertGreater(compute_score(boosted), compute_score(base))


class TestExportPrivacy(unittest.TestCase):
    def test_public_json_has_no_internal_fields(self):
        offer = make_offer()
        offer.score = compute_score(offer)
        public = public_offer_dict(offer)
        for forbidden in ("commissionRate", "estimatedCommission", "score",
                          "channelLinks", "isNew", "priceDropPct"):
            self.assertNotIn(forbidden, public)
        self.assertEqual(public["url"], offer.offer_link)

    def test_export_writes_both_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = Config(
                public_output=f"{tmp}/ofertas.json",
                internal_output=f"{tmp}/ofertas-interno.json",
            )
            offer = make_offer()
            offer.score = 80.0
            export_offers([offer], config)
            public = json.loads(Path(config.public_output).read_text())
            internal = json.loads(Path(config.internal_output).read_text())
            self.assertNotIn("score", json.dumps(public))
            self.assertNotIn("commission", json.dumps(public).lower())
            self.assertEqual(internal["offers"][0]["score"], 80.0)
            self.assertIn("commissionRate", internal["offers"][0])


class TestHistory(unittest.TestCase):
    def test_new_product_and_price_drop_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            history = History(f"{tmp}/hist.sqlite3")
            offer = make_offer(price=100.0)
            history.annotate_and_record([offer], now="2026-12-28T00:00:00+00:00")
            self.assertTrue(offer.is_new)

            cheaper = make_offer(price=80.0)
            history.annotate_and_record([cheaper], now="2026-12-29T00:00:00+00:00")
            self.assertFalse(cheaper.is_new)
            self.assertEqual(cheaper.price_drop_pct, 20.0)
            history.close()


class FakeResponse:
    def __init__(self, payload):
        self._body = json.dumps(payload).encode()

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class TestClientRetriesAndFallback(unittest.TestCase):
    def test_retry_then_success(self):
        calls = {"n": 0}

        def opener(request, timeout=None):
            calls["n"] += 1
            if calls["n"] < 3:
                raise TimeoutError("timeout simulado")
            return FakeResponse({"data": {"productOfferV2": {"nodes": MOCK_NODES[:1]}}})

        config = Config(app_id="fake", app_secret="fake", max_retries=3)
        client = ShopeeClient(config, opener=opener, sleep=lambda s: None)
        nodes = client.product_offers(keyword="potes", page=1, limit=5)
        self.assertEqual(len(nodes), 1)
        self.assertEqual(calls["n"], 3)

    def test_keyword_failure_falls_back_to_general_search(self):
        seen_queries = []

        def opener(request, timeout=None):
            body = json.loads(request.data.decode())
            seen_queries.append(body["query"])
            if "keyword" in body["query"]:
                raise TimeoutError("keyword timeout")
            return FakeResponse({"data": {"productOfferV2": {"nodes": MOCK_NODES[:2]}}})

        config = Config(app_id="fake", app_secret="fake", max_retries=1)
        client = ShopeeClient(config, opener=opener, sleep=lambda s: None)
        nodes = client.search_keyword_with_fallback("organizador", page=1, limit=5)
        self.assertEqual(len(nodes), 2)
        self.assertTrue(any("keyword" in q for q in seen_queries))
        self.assertTrue(any("keyword" not in q for q in seen_queries))


if __name__ == "__main__":
    unittest.main()
