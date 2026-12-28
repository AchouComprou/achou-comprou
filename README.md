# Automação Shopee 24h — Achou & Comprou

Base da automação que busca ofertas de **casa e utilidades** na Open API de
Afiliados da Shopee Brasil, seleciona os produtos pela estratégia interna
(boa avaliação, preço atrativo, boa comissão, vendas moderadas — evitando
produtos saturados — e ofertas novas ou com queda de preço) e exporta o
arquivo que alimenta o site público.

> A estratégia, a comissão e o score são informações internas. O arquivo
> público `ofertas.json` **não** contém comissão nem score; esses dados ficam
> apenas em `ofertas-interno.json`, que nunca deve ser publicado.

## O que ela faz

1. Busca produtos por palavras-chave configuráveis (`productOfferV2`),
   com retries, backoff e fallback para busca geral se a palavra-chave falhar.
2. Deduplica por produto/loja e filtra por avaliação, preço, vendas e comissão.
3. Calcula um score interno de potencial de venda.
4. Salva histórico de preços em SQLite (detecta produto novo e queda de preço).
5. Exporta `output/ofertas.json` (público, para o site) e
   `output/ofertas-interno.json` (interno).
6. Opcionalmente gera link curto com `sub_id` por canal
   (site / WhatsApp / Instagram) via `generateShortLink`, atrás da flag
   `GENERATE_SHORT_LINKS`. O `offerLink` já vem atribuído ao afiliado.

Somente biblioteca padrão do Python 3.10+ — sem dependências externas.

## Começar grátis no GitHub (recomendado para começar)

Dá para colocar o site no ar **sem pagar servidor**: o site fica no
**GitHub Pages** (grátis) e quem busca as ofertas a cada 2 horas é o
**GitHub Actions** (grátis em repositório público). O fluxo é:

1. O Actions roda o coletor com as suas credenciais guardadas nos
   *secrets* do repositório.
2. Ele publica **só** o arquivo público `docs/ofertas.json` (o arquivo
   interno e o histórico nunca são enviados).
3. O GitHub Pages mostra a vitrine em `docs/` já com as ofertas novas.

### Passo a passo

1. **Crie uma conta no GitHub** (github.com), se ainda não tiver.
2. **Crie um repositório público** novo, por exemplo `achou-comprou`.
   Público é importante: é o que deixa o Pages e o Actions gratuitos
   sem limite de minutos para este uso.
3. **Suba os arquivos deste projeto** para o repositório (pelo botão
   *Add file → Upload files*, arrastando a pasta inteira, ou por git).
   Confira se as pastas `docs/` e `.github/workflows/` foram junto —
   se o upload pelo navegador esconder a pasta `.github`, suba por git
   ou crie o arquivo `.github/workflows/atualizar-ofertas.yml` pelo
   botão *Add file → Create new file* colando o conteúdo.
   **Nunca suba o arquivo `.env`** — ele já está no `.gitignore`.
4. **Cadastre as credenciais como secrets:** no repositório, vá em
   **Settings → Secrets and variables → Actions → New repository secret**
   e crie dois secrets:
   - `SHOPEE_AFFILIATE_APP_ID` — o seu ID de afiliado;
   - `SHOPEE_AFFILIATE_APP_SECRET` — a **senha nova** da API da Shopee.

   A senha vai **só aí**: nunca no código, nunca no chat, nunca em print.
   Depois de salvar, nem você consegue ver o valor de volta — é assim mesmo.
5. **Ative o site:** em **Settings → Pages**, em *Build and deployment*,
   escolha *Deploy from a branch*, branch `main` e pasta **`/docs`**, e salve.
   Em 1–2 minutos o endereço aparece nessa mesma tela, algo como
   `https://SEU-USUARIO.github.io/achou-comprou/`.
6. **Rode a primeira atualização na mão:** aba **Actions** →
   *Atualizar ofertas* → **Run workflow**. Acompanhe até ficar verde.
   Depois disso ele roda sozinho a cada 2 horas.
7. **Confira o site:** abra o endereço do Pages. Os produtos de
   demonstração devem ter sido trocados pelas ofertas reais, com os
   seus links. Se o workflow ficar vermelho, clique nele para ver o
   erro — as ofertas anteriores continuam no site enquanto isso.

### Limites do modo grátis (importante saber)

- **A atualização pode atrasar.** O agendamento do GitHub é “melhor
  esforço”: em horários de pico, a rodada das 2 horas pode demorar
  alguns minutos a mais, e raramente uma rodada é pulada. Para
  ofertas, isso é aceitável no começo.
- **O repositório é público:** qualquer pessoa pode ver o código e as
  ofertas publicadas. A **senha não vaza**: ela fica nos *secrets*,
  que ninguém vê — nem no código, nem nos logs. O arquivo interno
  (comissão/score) e o histórico também nunca são publicados.
- **Endereço é o do GitHub** (`usuario.github.io/...`). Domínio
  próprio (ex.: `achoucomprou.com.br`, ~R$ 40/ano no Registro.br) é
  opcional depois e liga no mesmo Pages em Settings → Pages.
- Se o repositório ficar **60 dias sem nenhuma atividade**, o GitHub
  pausa os agendamentos; basta abrir a aba Actions e reativar.
  (Os commits de atualização contam como atividade.)
- Quando o projeto crescer (mais lojas, postagem automática no
  WhatsApp/Instagram, atualização mais frequente), aí sim vale migrar
  para o servidor/VPS descrito abaixo — o mesmo coletor roda lá sem
  mudanças.

## Configuração

As credenciais **nunca** vão no código. Elas são lidas de variáveis de
ambiente, normalmente do arquivo `.env` local no servidor:

```bash
cp .env.example .env
# edite o .env e preencha SHOPEE_AFFILIATE_APP_ID e SHOPEE_AFFILIATE_APP_SECRET
chmod 600 .env
```

O AppID e a Senha ficam no portal do afiliado da Shopee, em **Abrir API**.
Não envie a senha por chat, e-mail ou print de tela.

Principais variáveis (veja `.env.example`): `KEYWORDS`, `MIN_RATING`,
`MIN_PRICE`, `MAX_PRICE`, `MIN_SALES`, `MAX_SALES`, `MIN_COMMISSION_RATE`,
`MAX_OFFERS`, `INTERVAL_SECONDS`, `GENERATE_SHORT_LINKS`.

## Rodar localmente (teste)

```bash
python3 shopee_automation.py --once     # uma execução
python3 shopee_automation.py --loop     # contínuo, no intervalo do .env
```

Saídas em `output/ofertas.json` e `output/ofertas-interno.json`;
histórico em `data/historico.sqlite3`.

## Implantação em VPS com Docker (quando quiser sair do grátis)

Pré-requisitos: uma VPS Linux (1 vCPU / 1 GB já basta) com Docker e
Docker Compose instalados.

```bash
# 1. Envie a pasta do projeto para a VPS (scp, git privado, etc.)
# 2. Na VPS, dentro da pasta:
cp .env.example .env
nano .env            # preencha AppID e a SENHA NOVA da API
chmod 600 .env

# 3. Suba o serviço (loop 24h, reinicia sozinho)
docker compose up -d --build

# 4. Acompanhe os logs
docker compose logs -f

# 5. Confira as saídas
ls -la output/ data/
cat output/ofertas.json
```

Para atualizar o código depois: `docker compose up -d --build`.
Para parar: `docker compose down` (os dados em `data/` e `output/` permanecem).

### Alternativa sem Docker: systemd timer

Se preferir rodar uma vez por hora via agendador do sistema:

```ini
# /etc/systemd/system/achou-comprou.service
[Unit]
Description=Automacao Shopee Achou & Comprou
After=network-online.target

[Service]
Type=oneshot
WorkingDirectory=/opt/achou-comprou-automation
EnvironmentFile=/opt/achou-comprou-automation/.env
ExecStart=/usr/bin/python3 shopee_automation.py --once
```

```ini
# /etc/systemd/system/achou-comprou.timer
[Unit]
Description=Roda a automacao de hora em hora

[Timer]
OnCalendar=hourly
Persistent=true

[Install]
WantedBy=timers.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now achou-comprou.timer
journalctl -u achou-comprou.service -f   # logs
```

Cron também funciona: `0 * * * * cd /opt/achou-comprou-automation && python3 shopee_automation.py --once >> automacao.log 2>&1`

## Logs e backup

- Com Docker, os logs ficam no `docker compose logs` (rotação configurada
  no `docker-compose.yml`: 10 MB × 3 arquivos).
- Backup do histórico (importante para detectar queda de preço):

```bash
# cópia consistente mesmo com o serviço rodando
sqlite3 data/historico.sqlite3 ".backup 'backup-historico-$(date +%F).sqlite3'"
```

Agende esse backup diariamente e guarde uma cópia fora da VPS.

## Testes

Testes offline com dados mockados (sem rede e sem credenciais reais):

```bash
python3 -m unittest discover -s tests -v
python3 -m py_compile shopee_automation.py tests/test_automation.py
```

## Estrutura

```
shopee_automation.py   # automação (coleta, filtros, score, histórico, exportação)
docs/                  # site público (GitHub Pages): index.html, style.css, app.js, ofertas.json
.github/workflows/     # atualização automática grátis a cada 2 horas (Actions)
tests/                 # testes offline
Dockerfile             # imagem do serviço 24h (modo VPS)
docker-compose.yml     # sobe o serviço com volumes data/ e output/
.env.example           # modelo de configuração (copiar para .env no servidor)
data/                  # SQLite de histórico (não versionar; no Actions vive no cache)
output/                # ofertas.json (público) e ofertas-interno.json (interno, nunca publicar)
```

## Próximos passos para produção

1. Subir o projeto no GitHub, cadastrar os dois secrets e ativar o
   Pages (seção “Começar grátis no GitHub” acima).
2. Registrar o domínio próprio do site quando quiser (opcional).
3. Ligar a distribuição: grupo/status do WhatsApp e Reels/stories do
   Instagram com “comente EU QUERO”, usando os links por canal.
4. Adicionar as demais plataformas (Amazon, Mercado Livre, Magalu).
5. Migrar para VPS quando o volume justificar (o coletor já está pronto).
