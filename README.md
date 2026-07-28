# CPTS — Construction Procurement Tracking System

A full-stack procurement platform that takes a construction material request from
first submission all the way to an issued purchase order — with value-tiered
approval routing, weighted supplier-quotation scoring, a full audit trail, and
two optional, safely-bounded LLM features.

Built with Flask, MySQL, and Docker.

![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-3.0-000000?logo=flask&logoColor=white)
![MySQL](https://img.shields.io/badge/MySQL-8.0-4479A1?logo=mysql&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)
![Tests](https://img.shields.io/badge/tests-81%20passing-2ea44f)

---

## Why

Construction contractors often track material procurement across spreadsheets and
email: requests get lost, approvals bypass the right sign-offs, and purchase
orders go out without proper authorization. CPTS replaces that with a single
system where every request follows the correct approval chain for its value,
every decision is recorded, and the state of every order is always visible.

## What it does

A material request flows through the full lifecycle:

1. **Raise** — a site engineer submits a request with material line items.
2. **Approve** — the request is routed through the management chain based on its
   value (a decision table: Project Manager → Procurement Manager → Commercial
   Manager → General Manager as the amount rises).
3. **Quote & compare** — procurement records supplier quotations; the system
   recommends the best one using a **weighted score** (price, delivery, supplier
   performance, payment terms), excluding non-compliant bids.
4. **Issue** — a purchase order is raised from the recommendation. Framework
   suppliers under a threshold auto-issue; everything else needs a final sign-off.
5. **Report** — dashboards, Excel exports, and printable purchase orders.

Every approval is written to an audit log, and a database trigger flips the
request to _Issued_ when its PO is issued.

## Highlights

- **Rules-driven approval engine** — value-tiered routing and weighted quotation
  scoring implemented as explicit, testable decision tables, kept separate from
  the web layer.
- **Role-based access** across seven roles, with bcrypt authentication and
  failed-attempt account lockout.
- **Versioned database migrations** — schema changes are numbered SQL files
  applied once each and tracked in the database, so the schema evolves forward
  without wiping data.
- **Two optional LLM features, both off by default and provider-pluggable**
  (Anthropic API or local Ollama):
  - **Request drafting** — turns a free-text description ("40 tonnes of T16 rebar
    and 200 cement bags") into structured, validated line items matched to the
    material catalogue. The AI proposes; the human confirms.
  - **Natural-language reporting (grounded RAG)** — answers plain-English
    questions ("which suppliers are slowest on delivery?") strictly from
    figures computed in SQL, so it can quote real numbers but never invent them.
- **First-run setup, no shipped credentials** — the app starts empty and creates
  its first administrator through a one-time setup page.
- **81 automated tests** (unit + integration) and **one-command deployment**.

## Tech stack

| Layer         | Tools                                                                     |
| ------------- | ------------------------------------------------------------------------- |
| Backend       | Python, Flask, gunicorn                                                   |
| Database      | MySQL 8, connection pooling, custom migration runner                      |
| Frontend      | Server-rendered Jinja2, vanilla JS, CSS                                   |
| AI (optional) | Anthropic API / Ollama, structured outputs, retrieval-augmented reporting |
| Infra         | Docker, Docker Compose                                                    |
| Testing       | pytest (81 tests)                                                         |
| Reports       | openpyxl (Excel), browser print-to-PDF                                    |

---

## Quick start

Requires [Docker](https://www.docker.com/products/docker-desktop/) — nothing else.

```bash
git clone https://github.com/<your-username>/cpts.git
cd cpts
cp .env.example .env
docker compose up --build
```

Open **http://localhost:5000**.

On first launch there are no accounts — the login page offers **Create the
administrator account** (a one-time setup). That admin then adds the rest of the
team from Master Data → Users.

**Want a ready-made cast to explore instead?** Set `SEED_DEMO=true` in `.env`
before the first run to load demo users (all password `cpts123`:
`site.engineer@cpts.ae`, `pm@cpts.ae`, `prm@cpts.ae`, `procurement@cpts.ae`,
`cm@cpts.ae`, `gm@cpts.ae`) plus sample data.

Stop with `docker compose down` (keeps data) or `docker compose down -v` (wipes it).

### Try the full flow

Log in as the site engineer and raise a request → approve it as the Project
Manager → add quotations and compare them as procurement → raise the purchase
order. Watch the status move **Pending → Approved → Issued** and the approval
trail build up.

---

## Configuration

Settings live in `.env` (copy from `.env.example`). Common ones:

| Variable                         | Purpose                                                               | Default         |
| -------------------------------- | --------------------------------------------------------------------- | --------------- |
| `DB_PASSWORD`                    | MySQL root password                                                   | `cpts_password` |
| `SEED_DEMO`                      | Load demo users + sample data                                         | `false`         |
| `FLASK_SECRET_KEY`               | Session key (blank = auto-generated per run; set for stable sessions) | _(blank)_       |
| `WEB_HOST_PORT` / `DB_HOST_PORT` | Host ports (change if already in use)                                 | `5000` / `3306` |
| `AI_PROVIDER`                    | `none`, `anthropic`, or `ollama`                                      | `none`          |

### Optional AI

Both AI features are **off by default and cost nothing** — with `AI_PROVIDER=none`
they're hidden and no external call is ever made. To enable them:

- `AI_PROVIDER=anthropic` — set your own `ANTHROPIC_API_KEY` (a new account's free
  starter credits comfortably cover the small calls).
- `AI_PROVIDER=ollama` — run a local [Ollama](https://ollama.com) model; fully
  free and offline.

No API key is ever stored in the repo — `.env` is git-ignored.

## Tests

With the stack running:

```bash
make test
```

The suite (81 tests, run against an isolated `cpts_test` database) covers the
decision tables, authentication and lockout, the request/approval/PO workflow,
master-data management, migrations, exports, first-run setup, and both AI
features — with the model boundary mocked so tests are fast, deterministic, and
free.

## Project structure

```
cpts/
├── docker-compose.yml       MySQL + web app
├── Dockerfile
└── app/
    ├── app.py               Flask routes
    ├── auth.py              auth, sessions, lockout
    ├── decision_tables.py   approval routing + weighted quotation scoring
    ├── db.py                pooled MySQL access
    ├── migrate.py           migration runner
    ├── migrations/          versioned schema (*.sql)
    ├── master_data.py       admin CRUD for lookup data
    ├── exports.py           Excel report exports
    ├── ai.py                pluggable LLM backend
    ├── reporting.py         grounded natural-language reporting
    ├── setup.py             one-time admin registration
    ├── templates/           Jinja2 views
    └── tests/               pytest suite
```

## Design notes

A few deliberate decisions that shape the system:

- **The LLM never decides anything auditable.** Approvals and quotation scoring
  are deterministic decision-table logic; the AI only assists (drafting inputs,
  phrasing report answers). This keeps the parts that matter reviewable and
  reproducible.
- **Reporting is grounded, not generative.** The app computes every figure in SQL
  and the model may only quote those figures, so natural-language answers can't
  fabricate numbers.
- **Schema changes are migrations, not rebuilds.** The database can evolve
  forward on a running deployment without losing data.
- **Secure defaults.** No credentials ship in the repo; AI is off; production
  refuses to start without a real secret key.

License

Released under the MIT License.
