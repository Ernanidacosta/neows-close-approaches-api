# NeoWs Close Approaches API

Coleta dados de **aproximações de asteroides à Terra** da API pública
[NASA NeoWs](https://api.nasa.gov/) (Near Earth Object Web Service), armazena em
**PostgreSQL** e disponibiliza uma **API REST** de consulta documentada com **Swagger**.

Stack: Python 3.12 · FastAPI · SQLAlchemy 2 · Alembic · PostgreSQL 16 · httpx · Pydantic v2 ·
pytest · ruff · Docker Compose · uv.

## Demo online

- Swagger: `https://<URL-DO-RENDER>/docs` *(preenchido após o deploy)*
- Hospedada no plano Free do Render: **o primeiro acesso após um período sem uso leva cerca de
  1 minuto** (o serviço "acorda"); depois responde normalmente.
- Consultas (`GET`) são abertas. `POST /collect` é **protegido por token** na demo (header
  `X-Collect-Token`).
- Os dados são atualizados **diariamente** por um workflow agendado do GitHub Actions
  (janela hoje .. hoje+6).

O caminho principal para avaliar o projeto continua sendo o [Docker local](#execução-com-docker).

## Sumário

- [Demo online](#demo-online)
- [Por que a NeoWs](#por-que-a-neows)
- [Arquitetura](#arquitetura)
- [Modelo de dados](#modelo-de-dados)
- [Pré-requisitos](#pré-requisitos)
- [Chave da NASA](#chave-da-nasa)
- [Execução com Docker](#execução-com-docker)
- [Endpoints](#endpoints)
- [Acesso remoto](#acesso-remoto)
- [Deploy no Render](#deploy-no-render)
- [Logs](#logs)
- [Problemas comuns](#problemas-comuns)
- [Desenvolvimento local, testes e lint](#desenvolvimento-local-testes-e-lint)
- [Decisões e trade-offs](#decisões-e-trade-offs)
- [Estrutura de pastas](#estrutura-de-pastas)

## Por que a NeoWs

O desafio pede um GET em API pública com **parâmetros dinâmicos na URL** e **autenticação por
chave de API**. O endpoint `/feed` da NeoWs atende exatamente a isso:

```
GET https://api.nasa.gov/neo/rest/v1/feed?start_date=2026-12-29&end_date=2026-12-30&api_key=SUA_CHAVE
```

- `start_date` / `end_date` são dinâmicos (informados no CLI ou no endpoint de coleta);
- `api_key` autentica a requisição;
- os dados são naturalmente relacionais (um asteroide tem várias aproximações), o que permite
  demonstrar modelagem com chave estrangeira, constraints e idempotência.

A NASA limita o `/feed` a **7 dias por requisição**; a aplicação valida isso antes de chamar a API.

## Arquitetura

```
           ┌──────────────────────────┐        ┌───────────────────┐
 CLI ────▶ │ services/collector.py    │ ─────▶ │ clients/          │ ──HTTP──▶ NASA NeoWs
 POST      │ (validação + persistência│        │ nasa_neows.py     │
 /collect  │  idempotente)            │        │ (httpx, retry,    │
           └────────────┬─────────────┘        │  parsing)         │
                        │                      └───────────────────┘
                        ▼
                  PostgreSQL ◀──── services/queries.py ◀──── api/routes.py ◀──── GET /approaches ...
```

- **`app/clients/nasa_neows.py`** — só HTTP + conversão do JSON para objetos imutáveis
  (`Decimal` para valores numéricos, `datetime` UTC a partir de `epoch_date_close_approach`).
  Timeout explícito, retry com backoff exponencial em `429`, `5xx` e erros de rede.
- **`app/services/collector.py`** — grava em uma transação com `INSERT ... ON CONFLICT`.
- **`app/services/queries.py`** — consultas de leitura (filtros, ordenação, paginação).
- **`app/api/`** — rotas FastAPI finas, schemas de resposta explícitos e dependências.
- **`alembic/`** — o schema é criado **somente por migration** (sem `create_all`).

## Modelo de dados

```mermaid
erDiagram
    asteroids ||--o{ close_approaches : "tem"
    asteroids {
        varchar neo_id PK "id da NASA"
        varchar name "NOT NULL"
        numeric absolute_magnitude_h
        numeric diameter_min_m "CHECK >= 0"
        numeric diameter_max_m "CHECK >= diameter_min_m"
        boolean is_potentially_hazardous "NOT NULL, indexado"
        varchar nasa_jpl_url
        timestamptz created_at "default now()"
        timestamptz updated_at "default now()"
    }
    close_approaches {
        bigint id PK "identity"
        varchar neo_id FK "ON DELETE CASCADE"
        timestamptz approach_at "NOT NULL, indexado"
        numeric velocity_km_s "CHECK >= 0"
        numeric miss_distance_km "CHECK >= 0"
        numeric miss_distance_lunar "CHECK >= 0"
        varchar orbiting_body
        timestamptz collected_at "default now()"
    }
```

- `UNIQUE (neo_id, approach_at)` em `close_approaches` garante que a mesma aproximação não seja
  gravada duas vezes (e o índice também serve às buscas por asteroide).
- **Idempotência**: asteroides usam `ON CONFLICT (neo_id) DO UPDATE` (a NASA pode revisar
  diâmetro/classificação; `updated_at` registra a última coleta que tocou o registro);
  aproximações usam `ON CONFLICT (neo_id, approach_at) DO NOTHING`. Rodar a mesma coleta
  N vezes produz o mesmo estado.
- `NUMERIC` sem precisão fixa preserva exatamente os valores enviados pela NASA (que chegam como
  strings com até 16 dígitos). Na API eles são expostos como números JSON.
- `approach_at` vem de `epoch_date_close_approach` (milissegundos UTC), mais preciso que a string
  `close_approach_date_full`.

## Pré-requisitos

- Docker com Docker Compose v2 (para rodar tudo em containers);
- Opcional, para desenvolvimento local: [uv](https://docs.astral.sh/uv/) (instala o Python 3.12
  automaticamente) e `make`.

## Chave da NASA

1. Gere uma chave gratuita em <https://api.nasa.gov/> (formulário "Generate API Key"; chega na
   hora, por e-mail).
2. Ou use `DEMO_KEY` para testar — funciona, mas tem limite baixo por IP (aprox. 30 requisições
   por hora e 50 por dia).

A chave é lida da variável `NASA_API_KEY`, nunca é gravada na imagem e **nunca aparece em logs
ou mensagens de erro** (os loggers do httpx, que registrariam a URL completa, ficam em
`WARNING`, e mensagens de erro da NASA são higienizadas).

## Execução com Docker

```bash
cp .env.example .env              # ajuste NASA_API_KEY se tiver uma chave própria
docker compose up -d --build      # sobe PostgreSQL + API (aplica as migrations ao iniciar)
```

O compose sobe:

| Serviço     | Descrição                                                                 |
|-------------|---------------------------------------------------------------------------|
| `db`        | `postgres:16-alpine`, healthcheck `pg_isready`, volume nomeado `pgdata`, publicado em `127.0.0.1:5433` |
| `api`       | roda `alembic upgrade head` e inicia o uvicorn na porta 8000              |
| `collector` | mesma imagem, executa o CLI de coleta (perfil `tools`, sob demanda)       |

Fluxo principal — coletar e consultar **sem argumentos** (janela padrão: hoje .. hoje+6, UTC):

```bash
docker compose run --rm collector collect          # coleta os próximos 7 dias
curl http://localhost:8000/approaches              # consulta a mesma janela
```

Rodar a coleta de novo retorna `"approaches_inserted": 0` — nada é duplicado.

Com datas explícitas (até 7 dias por coleta):

```bash
docker compose run --rm collector collect --start 2026-12-29 --end 2026-12-30
# {"start_date": "2026-12-29", "end_date": "2026-12-30", "asteroids_upserted": 5, "approaches_received": 5, "approaches_inserted": 5}
```

A coleta também pode ser disparada pelo Swagger via `POST /collect`; os campos de data já abrem
preenchidos com hoje e hoje+6 (o schema OpenAPI é gerado com as datas do dia a cada acesso).
O Swagger UI não oferece seletor de calendário: digite as datas no formato `YYYY-MM-DD`.

- Swagger UI: <http://localhost:8000/docs>
- ReDoc: <http://localhost:8000/redoc>
- OpenAPI JSON: <http://localhost:8000/openapi.json>

Para encerrar: `docker compose down` (mantém os dados) ou `docker compose down -v` (apaga o volume).

Atalhos equivalentes com `make`: `make up`, `make collect` (ou
`make collect START=2026-12-29 END=2026-12-30`), `make logs`, `make down`.

### Janela de datas padrão

Vale para o CLI, `POST /collect`, `GET /approaches` e `GET /approaches/closest`. Datas são dias
UTC no formato `YYYY-MM-DD`, inclusivos, resolvidas **a cada requisição** (nunca fixadas no
startup):

| Informado               | Período usado                     |
|-------------------------|-----------------------------------|
| nenhuma data            | hoje .. hoje + 6                  |
| só `start_date`         | `start_date` .. `start_date` + 6  |
| só `end_date`           | `end_date` − 6 .. `end_date`      |
| as duas                 | exatamente o informado            |

- `end_date < start_date` → `422`.
- O limite de **7 dias vale só para a coleta** (restrição da NASA); consultas aceitam qualquer
  intervalo explícito, por exemplo um ano inteiro.
- Só `end_date` gera a janela de 7 dias *terminando* nessa data: usar "hoje" como início
  inverteria o intervalo sempre que `end_date` estivesse no passado.
- **Trade-off**: consultar sem datas mostra só a janela atual. Histórico coletado fora dela
  continua no banco, mas exige datas explícitas (`?start_date=...&end_date=...`).
- As respostas de `/approaches` trazem `start_date`/`end_date` efetivamente aplicados.

## Endpoints

| Método | Rota                   | Descrição                                                        |
|--------|------------------------|------------------------------------------------------------------|
| GET    | `/health`              | Status da API e da conexão com o banco (503 se o banco cair)     |
| GET    | `/approaches`          | Lista aproximações com dados do asteroide, filtros e paginação   |
| GET    | `/approaches/closest`  | Aproximação de menor distância no período (404 se não houver)    |
| GET    | `/asteroids/{neo_id}`  | Asteroide + histórico de aproximações (404 se não existir)       |
| POST   | `/collect`             | Coleta na NASA para o período informado (mesma lógica do CLI). Exige `X-Collect-Token` se `COLLECT_TOKEN` estiver definido (401 caso contrário) |

Parâmetros de `/approaches`:

| Parâmetro    | Tipo / valores                              | Padrão        |
|--------------|---------------------------------------------|---------------|
| `start_date` | `YYYY-MM-DD` (dia UTC, inclusivo)           | hoje          |
| `end_date`   | `YYYY-MM-DD` (dia UTC, inclusivo)           | hoje + 6      |
| `hazardous`  | `true` / `false`                            | —             |
| `order_by`   | `approach_at`, `miss_distance`, `velocity`  | `approach_at` |
| `direction`  | `asc`, `desc`                               | `asc`         |
| `limit`      | 1 a 500                                     | 50            |
| `offset`     | ≥ 0                                         | 0             |

Exemplos:

```bash
curl http://localhost:8000/health
# {"status":"ok","database":"ok"}

# Coleta sob demanda da janela padrão (hoje .. hoje+6)
curl -X POST http://localhost:8000/collect

# Aproximações da janela padrão
curl http://localhost:8000/approaches

# Potencialmente perigosos da janela padrão, das mais próximas para as mais distantes
curl "http://localhost:8000/approaches?hazardous=true&order_by=miss_distance&limit=10"

# A passagem mais próxima da janela padrão
curl http://localhost:8000/approaches/closest

# Período explícito (fora da janela padrão): as mais rápidas, segunda página
curl "http://localhost:8000/approaches?start_date=2026-12-29&end_date=2026-12-30&order_by=velocity&direction=desc&limit=2&offset=2"

# Detalhe de um asteroide com histórico completo (independe de datas)
curl http://localhost:8000/asteroids/3177201
```

Exemplo de item retornado por `/approaches`:

```json
{
  "id": 4,
  "approach_at": "2026-12-30T10:21:00Z",
  "velocity_km_s": 17.2193642306,
  "miss_distance_km": 7939188.102565076,
  "miss_distance_lunar": 20.6443057772,
  "orbiting_body": "Earth",
  "collected_at": "2026-12-29T21:14:08.325024Z",
  "asteroid": {
    "neo_id": "2005693",
    "name": "5693 (1993 EA)",
    "is_potentially_hazardous": true,
    "absolute_magnitude_h": 16.78,
    "diameter_min_m": 1170.9948272004,
    "diameter_max_m": 2618.4240349208,
    "nasa_jpl_url": "https://ssd.jpl.nasa.gov/tools/sbdb_lookup.html#/?sstr=2005693"
  }
}
```

A página de `/approaches` tem o formato
`{"start_date": "...", "end_date": "...", "total": N, "limit": 50, "offset": 0, "items": [...]}`.

Banco vazio retorna lista vazia (`{"total": 0, ..., "items": []}`), não erro. Parâmetros
inválidos (datas fora do formato, `end_date < start_date`, `limit > 500`, janela de coleta maior
que 7 dias) retornam `422`. Falha na NASA durante `POST /collect` retorna `502`.

## Acesso remoto

A API escuta em `0.0.0.0:8000` dentro do container e a porta é publicada em todas as interfaces do
host (`API_PORT`, padrão 8000). Para acessar de outra máquina:

1. Suba o projeto em um servidor/VM com Docker (`git clone` + passos de
   [Execução com Docker](#execução-com-docker));
2. Libere a porta TCP 8000 no firewall / security group do provedor;
3. Acesse `http://<IP-ou-DNS-do-servidor>:8000/docs`.

O PostgreSQL é publicado apenas em `127.0.0.1:5433` do host (`POSTGRES_PORT`), portanto **não**
fica exposto à rede.
Em produção, recomenda-se colocar um proxy reverso com HTTPS (ex.: Nginx/Caddy) na frente da API
e trocar as credenciais padrão do banco no `.env`. Sem abrir portas, também é possível usar um
túnel SSH: `ssh -L 8000:localhost:8000 usuario@servidor` e abrir `http://localhost:8000/docs`.

Outra opção, sem servidor próprio, é o [deploy no Render](#deploy-no-render).

## Deploy no Render

O arquivo [`render.yaml`](render.yaml) (Blueprint) descreve a demo no plano Free: a API
(construída pelo mesmo `Dockerfile`) e um PostgreSQL 16, ambos na região `virginia`, ligados pela
rede privada do Render. O banco não aceita conexões da internet (`ipAllowList: []`), e o deploy
automático só acontece depois que o CI do GitHub passa (`autoDeployTrigger: checksPass`).

Como a aplicação se adapta ao Render, sem configuração extra:

- escuta na porta da variável `PORT`, injetada pelo Render (padrão local: 8000);
- aceita `DATABASE_URL` no formato `postgresql://...` do Render (convertida para o driver
  psycopg 3);
- aplica as migrations ao iniciar o container (o plano Free não tem pre-deploy command).

Passo a passo:

1. Gere uma chave da NASA em <https://api.nasa.gov/> (a `DEMO_KEY` funciona, mas o limite por
   IP é baixo e o IP de saída do Render é compartilhado).
2. Gere um token para proteger a coleta:

   ```bash
   python -c "import secrets; print(secrets.token_urlsafe(32))"
   ```

3. No [Render Dashboard](https://dashboard.render.com): **New → Blueprint** → selecione este
   repositório → preencha `NASA_API_KEY` e `COLLECT_TOKEN` quando solicitado → **Apply**.
   Os valores marcados como `sync: false` só são pedidos nessa criação inicial; depois, altere-os
   em *Environment* no serviço.
4. Aguarde o deploy e faça a primeira coleta (o primeiro acesso pode levar ~1 min):

   ```bash
   curl -X POST "https://<URL-DO-RENDER>/collect" -H "X-Collect-Token: <SEU_TOKEN>"
   ```

5. Configure a atualização diária no GitHub (workflow `.github/workflows/collect.yml`, todo dia
   às 09:00 UTC, ou manualmente em *Actions → Daily collect → Run workflow*):

   ```bash
   gh secret set COLLECT_TOKEN          # cole o mesmo token do passo 2
   gh variable set DEMO_URL --body "https://<URL-DO-RENDER>"
   ```

   Enquanto `DEMO_URL` ou `COLLECT_TOKEN` não estiverem configurados, o workflow só emite um
   aviso e termina com sucesso. Se o token estiver errado, ele falha após as tentativas
   (`curl` repete qualquer erro, por causa do cold start).

Limites do plano Free (documentação do Render):

- o serviço dorme após **15 min sem tráfego** e leva **~1 min** para acordar;
- o PostgreSQL Free tem **1 GB** e **expira 30 dias após a criação** (é preciso recriá-lo, e a
  próxima coleta repovoa a janela atual);
- não há shell nem jobs avulsos no plano Free; por isso a coleta é feita via `POST /collect`.
- O GitHub desativa workflows agendados em repositórios públicos sem atividade por 60 dias;
  nesse caso, basta reativá-lo na aba *Actions*.

Para testar a proteção da coleta localmente, defina `COLLECT_TOKEN` no `.env` e recrie a API
(`docker compose up -d`); vazio, a coleta fica aberta. No Swagger, use o botão **Authorize**
para enviar o header.

## Logs

Texto simples, num único formato para a aplicação e o uvicorn
(`2026-12-29 21:20:27,701 INFO app.services.collector: ...`), em stdout/stderr do container
(`docker compose logs api`). Nível ajustável por `LOG_LEVEL`.

| Evento                                         | Nível            |
|------------------------------------------------|------------------|
| Resumo de cada coleta (asteroides/aproximações) | INFO            |
| Requisições HTTP (log de acesso do uvicorn)    | INFO             |
| Retry de chamada à NASA (429/5xx/rede)         | WARNING          |
| `POST /collect` com janela inválida (422)      | INFO             |
| `POST /collect` com falha na NASA (502)        | WARNING          |
| `POST /collect` sem token / token errado (401) — nunca o valor | WARNING |
| `/health` sem banco (503) — só o tipo da exceção | ERROR          |
| CLI: erro de uso / erro da NASA                | WARNING / ERROR  |

A chave da NASA **nunca** aparece nos logs: o httpx (que registraria a URL com `api_key`) fica em
`WARNING`, e mensagens de erro da NASA são higienizadas antes de logar. A falha de `/health`
registra só o tipo da exceção, sem DSN, usuário ou senha do banco.

## Problemas comuns

- **`port is already allocated` ao subir o compose**: outra aplicação já usa a porta no host.
  Ajuste `API_PORT` (padrão 8000) e/ou `POSTGRES_PORT` (padrão 5433) no `.env` e rode
  `docker compose up -d` de novo. Se mudar `POSTGRES_PORT`, ajuste também a porta em
  `DATABASE_URL`/`TEST_DATABASE_URL` para uso fora do Docker.
- **`NeoWs returned HTTP 429` na coleta**: o limite da `DEMO_KEY` é por IP e baixo. Gere uma chave
  própria e gratuita em <https://api.nasa.gov/>, coloque em `NASA_API_KEY` no `.env` e recrie os
  containers (`docker compose up -d`).
- **`NeoWs returned HTTP 403`**: chave inválida em `NASA_API_KEY`.
- **Recomeçar do zero** (apaga o banco): `docker compose down -v` e depois
  `docker compose up -d --build`.

## Desenvolvimento local, testes e lint

```bash
uv sync                            # cria .venv com Python 3.12 e dependências de dev
docker compose up -d --wait db     # PostgreSQL em localhost:5433 (app e testes)
uv run alembic upgrade head        # aplica as migrations (DATABASE_URL do .env)
uv run uvicorn app.main:app --reload
uv run python -m app.cli collect   # janela padrão; ou --start/--end YYYY-MM-DD
```

Testes:

```bash
make test        # sobe o db do compose e roda: uv run pytest
make lint        # ruff check + ruff format --check
```

- **Unitários** (`tests/unit`): parsing do client com fixture no formato real da NeoWs (respx),
  conversão para `Decimal`/timestamp UTC, regras da janela de datas e limite de 7 dias, retry em
  429/5xx/rede, ausência da chave em mensagens de erro e logs, CLI (incluindo logs de erro).
- **Integração** (`tests/integration`): rodam contra **PostgreSQL real** (não SQLite), com o
  schema criado pelas migrations do Alembic. Cobrem a idempotência do coletor e os endpoints
  (filtros, ordenação, paginação, janela padrão, 404, 422, 502), os defaults de data no
  `/openapi.json` e os logs de falha (sem chave nem credenciais) via `TestClient`. "Hoje" é
  injetado nos testes: nenhum depende do relógio real.
  - O banco é definido por `TEST_DATABASE_URL`
    (padrão `postgresql+psycopg://neows:neows@localhost:5433/neows_test`, o PostgreSQL do
    compose) e é criado
    automaticamente se não existir. Os dados de teste são truncados a cada teste.
  - Sem PostgreSQL acessível, os testes de integração são pulados com aviso; com `REQUIRE_DB=1`
    (usado no CI) eles falham.

O CI (GitHub Actions, `.github/workflows/ci.yml`) executa `ruff check`, `ruff format --check`,
`pytest` com um service PostgreSQL 16 e o build da imagem Docker.

## Decisões e trade-offs

- **Coleta desacoplada da consulta**: a API de leitura consulta só o banco; a NASA é chamada pelo
  CLI (ou `POST /collect`). Isso evita depender do limite da chave a cada leitura.
- **Endpoints síncronos**: o acesso ao banco é síncrono (SQLAlchemy + psycopg 3); o FastAPI
  executa endpoints `def` em threadpool. Mais simples que async e suficiente para o escopo.
- **Consolidação no client**: o `/feed` agrupa por data e o mesmo asteroide pode aparecer em mais
  de um dia da janela; os registros são unidos por `neo_id` antes da gravação (o PostgreSQL não
  permite que um `ON CONFLICT DO UPDATE` atinja a mesma linha duas vezes no mesmo comando).
- **Janela de 7 dias inclusiva** (`end - start <= 6 dias`), conservadora em relação ao limite
  documentado pela NASA. Períodos maiores devem ser coletados em várias execuções.
- **Floats na resposta JSON**: o banco guarda `NUMERIC` exato; a API expõe números JSON, mais
  práticos para consumidores. Se precisão decimal exata for exigida, bastaria serializar como string.
- **Token só na coleta**: as consultas são públicas; apenas `POST /collect` (que gasta cota da
  NASA e escreve no banco) pode exigir um token compartilhado (`COLLECT_TOKEN`), comparado em
  tempo constante. Suficiente para uma demo; não é um sistema de usuários.
- **Agendamento fora da aplicação**: na demo, um workflow do GitHub Actions chama
  `POST /collect` diariamente (cron jobs não são gratuitos no Render). Localmente, um `cron`
  chamando `docker compose run --rm collector collect` faria o mesmo.
- **Fora do escopo, de propósito**: autenticação de usuários, cache e filas.
- **Imagem Docker**: multi-stage, dependências travadas no `uv.lock`, usuário não-root (uid 10001),
  sem segredos (`.env` fica fora pelo `.dockerignore`), `HEALTHCHECK` em `/health`.

## Estrutura de pastas

```
.
├── alembic/                  # migrations (schema versionado)
│   └── versions/0001_create_asteroids_and_close_approaches.py
├── app/
│   ├── api/                  # rotas, schemas, dependências (inclui token da coleta) e OpenAPI
│   ├── clients/nasa_neows.py # cliente HTTP da NeoWs (retry, parsing, validação da janela)
│   ├── core/                 # configuração, logging e regras da janela de datas
│   ├── db/                   # base declarativa, modelos e sessão SQLAlchemy
│   ├── services/             # coletor (escrita idempotente) e consultas (leitura)
│   ├── cli.py                # python -m app.cli collect [--start ...] [--end ...]
│   └── main.py               # aplicação FastAPI
├── docker/start-api.sh       # migrations + uvicorn (porta via PORT, padrão 8000)
├── tests/
│   ├── fixtures/neows_feed.json
│   ├── unit/
│   └── integration/
├── .github/workflows/
│   ├── ci.yml                # lint, testes com PostgreSQL e build da imagem
│   └── collect.yml           # coleta diária na demo (POST /collect com token)
├── render.yaml               # Blueprint do Render (API + PostgreSQL, plano Free)
├── Dockerfile
├── docker-compose.yml
├── Makefile
├── .env.example
└── pyproject.toml / uv.lock
```
