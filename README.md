<div align="center">

# Spendwise

**Household money tracking with budgets that warn early, recurring bills, bank CSV import and spending insights.**

<p><a href="https://csjony.github.io/expense-api/app/"><img alt="Open the app" src="https://img.shields.io/badge/App-open%20now-b0245a?style=for-the-badge"></a>
<a href="https://spendwise-demo-4cq2.onrender.com/"><img alt="Live server" src="https://img.shields.io/badge/Live%20server-may%20take%20a%20minute%20to%20wake-1e293b?style=for-the-badge"></a>
<a href="https://csjony.github.io/expense-api/"><img alt="Demo site" src="https://img.shields.io/badge/Tour-screenshots-475569?style=for-the-badge"></a></p>

<sub>The app link opens at once with data recorded from the real server in CI. The live server saves changes too; it sleeps when idle, so its first visit can take up to a minute.</sub>

<p><a href="https://github.com/csjony/expense-api/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/csjony/expense-api/actions/workflows/ci.yml/badge.svg"></a>
<a href="https://github.com/csjony/expense-api/actions/workflows/pages.yml"><img alt="Demo site build" src="https://github.com/csjony/expense-api/actions/workflows/pages.yml/badge.svg"></a><br>
<img alt="Python 3.12" src="https://img.shields.io/badge/Python%203.12-3776AB?style=flat-square&logo=python&logoColor=white">
<img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white">
<img alt="PostgreSQL" src="https://img.shields.io/badge/PostgreSQL-4169E1?style=flat-square&logo=postgresql&logoColor=white">
<img alt="SQLAlchemy 2" src="https://img.shields.io/badge/SQLAlchemy%202-D71F00?style=flat-square">
<img alt="Docker" src="https://img.shields.io/badge/Docker-2496ED?style=flat-square&logo=docker&logoColor=white">
<img alt="pytest" src="https://img.shields.io/badge/pytest-0A9EDC?style=flat-square&logo=pytest&logoColor=white">
<img alt="license MIT" src="https://img.shields.io/badge/license%20MIT-64748b?style=flat-square"></p>

</div>

> Portfolio project, built with AI-assisted engineering.

![Spendwise walkthrough: overview, transactions, budgets, CSV import, insights and household roles](docs/walkthrough.gif)

A FastAPI and PostgreSQL REST API with a web app on top: JWT sign-in, household roles, an audit log, Alembic migrations, 25 tests against a real database, Docker and CI. API docs are at [`/docs`](https://spendwise-demo-4cq2.onrender.com/docs).

The live app runs on a free server that sleeps when idle, so the first visit can take about a minute; the data is made up and resets when it restarts. The demo site opens instantly: screenshots CI takes of the running app on every push.

## For reviewers

**What it shows, in 30 seconds**

- Multi-tenant data access done in one place: every query is scoped to the caller's household, and other households' records return 404, not 403.
- Money handled as `NUMERIC` and `Decimal`, with reports computed in SQL (`GROUP BY`, `FILTER`, `generate_series`).
- Concurrency and idempotency: recurring bills book once under row locks, and the same bank statement sent eight times at once is imported once. [`tests/test_same_moment.py`](tests/test_same_moment.py) proves both with real parallel connections.
- Joining a household needs a one-time code, not only the invited email, and a removed member loses access with their next request.
- Migrations that move real data, tested by building the test database from them.

**Code worth reading**

| File | Why |
| --- | --- |
| [`app/routers/auth.py`](app/routers/auth.py) | Invitation codes, slowed-down password guessing, sessions that can be ended |
| [`app/scope.py`](app/scope.py) | Household scoping, role checks and the audit helper every router uses |
| [`app/routers/budgets.py`](app/routers/budgets.py) | Budget pace: projects the month end from day-to-day spending plus bills still due |
| [`app/routers/recurring.py`](app/routers/recurring.py) | Books due payments exactly once with `SELECT ... FOR UPDATE` |
| [`app/routers/imports.py`](app/routers/imports.py) | CSV import: format detection and per-row fingerprints for de-duplication |
| [`alembic/versions/0002_households_accounts.py`](alembic/versions/0002_households_accounts.py) | A migration that turns single users into households and moves their data |
| [`tests/test_household.py`](tests/test_household.py) | Isolation between households and role enforcement |

## What it does

| | |
| --- | --- |
| **Households and roles** | Everyone in a household sees the same money. Owners invite people as owner, member or viewer (read-only, for an accountant). An invitation is a link that works once, for that email, for seven days. Owners can remove people and members can leave; there is always at least one owner. |
| **Accounts and transfers** | Checking, savings, credit card and cash, each with a live balance and month-end history. A transfer is two linked rows that move money without counting as income or spending, and deleting one side deletes both. |
| **Transactions** | Income and expenses with merchant, category, notes and tags. Search, filter by account, category, type, dates, amount and tag, sort, page, and export what matches to CSV. |
| **Budgets that warn early** | Per category per month. Day-to-day spending is projected to the month end at the current pace, bills still due are added as known amounts, and the budget warns when that lands over, or at 90%. |
| **Recurring payments** | Rent, salary and subscriptions book themselves on their day. Monthly rules keep their day (the 31st lands on the 30th in April and back on the 31st in May). Booking takes a row lock, so two people opening the app at once can't book a bill twice. |
| **Bank CSV import** | Reads comma or semicolon files, signed amounts or debit and credit columns, ISO, dotted and slashed dates, and `1.234,56` as well as `1,234.56`. Shows a preview first, suggests categories from earlier transactions with the same merchant, and fingerprints rows so importing the same statement twice adds nothing. |
| **Insights** | Spending through the month against last month, day by day; categories and merchants that moved; largest payments; savings rate; what subscriptions cost per month; 12 months of cash flow. |
| **Activity log** | Every change, with who made it, written in the same database transaction as the change. |

## Architecture

```mermaid
flowchart LR
  B[Browser: Spendwise web app<br/>plain JS, SVG charts] -->|JSON over HTTPS, bearer JWT| A
  subgraph A[FastAPI app]
    R[Routers<br/>auth, household, accounts, transactions,<br/>budgets, recurring, imports, reports, activity] --> S[scope.py<br/>household scoping, roles, audit]
    S --> M[SQLAlchemy 2.0 models]
  end
  M --> P[(PostgreSQL<br/>constraints, partial unique index,<br/>generate_series, FILTER, FOR UPDATE)]
  AL[Alembic migrations] --> P
```

```
app/
  main.py          FastAPI app, routers, /health, the web app at /
  models.py        Household, User, Invite, Account, Category, Transaction, Budget,
                   RecurringRule, AuditEvent
  schemas.py       Pydantic models for requests and responses (validation lives here)
  scope.py         Household scoping, role checks, the audit helper
  security.py      Argon2id hashing, JWT create and verify
  routers/         One file per area of the API
  demo.py          The public demo's made-up household and its year of money
  static/          The web app: index.html, app.css, app.js
alembic/versions/  0001 the original single-user schema, 0002 households and the rest,
                   0003 invitation codes, session numbers, each rule's own day
tests/             pytest against a real PostgreSQL database
```

Every request is scoped to the caller's household in one place (`scope.py`): records from another household return `404`, the same as missing ones, so ids can't be probed, and viewers get `403` on any write.

### Design decisions

- **Money is `NUMERIC(12,2)` and `Decimal`, never float.** Amounts are always positive; a `direction` of +1 or −1 says which way the money moved, so a balance is one `SUM(direction * amount)`.
- **Transfers are not spending.** Reports count `income` and `expense` only, so moving €800 to savings or paying off the card doesn't look like an €800 expense.
- **Reports are computed in SQL.** Monthly totals use `GROUP BY` and `FILTER`, cash flow uses `generate_series` so empty months show zeros, and account history computes six month-end balances in one query.
- **The schema migrates real data.** Migration 0002 turns each existing user into a household with a main account and moves their expenses, categories and budgets across; its downgrade restores the original tables. The tests build the schema by running the migrations, so a broken one fails CI.
- **Imports are idempotent.** Each row's fingerprint (date, amount, normalised merchant and how often that same row appears in the file) is stored under a partial unique index per account.
- **Rules live in the database too.** Check constraints keep amounts positive and budget months on the first day; unique constraints stop duplicate accounts, categories and budgets; budgets are an upsert, so repeating a `PUT` is safe.

### Security

- Argon2id password hashing, HS256 JWTs with the algorithm pinned and `sub` and `exp` required; the secret must be at least 32 characters or the app won't start.
- Sign-in gives the same answer, in the same time, for a wrong password and an unknown email, and pauses for 15 minutes after 10 wrong passwords for one email. That count is kept in PostgreSQL, so every copy of the app shares it. The cost of counting per email: someone can pause another person's sign-in on purpose, though not the sessions they already have.
- Tokens carry a session number. Changing the password or "Sign out everywhere" raises it, and every older token stops working.
- Joining a household takes the code from the invitation link. Registration doesn't verify emails, so an invited address alone opens nothing. Only the code's SHA-256 is stored, and the link keeps it after the `#`, out of server logs.
- Roles are checked on the server for every write, not only hidden in the web app.
- Uploads are capped at 2 MB and 5,000 rows and parsed as text, never executed. Exported cells that a spreadsheet would run as a formula are written as text. Input lengths, currency codes, colours, amounts and dates are validated.
- A Content-Security-Policy allows only the app's own scripts, and answers with personal data are never cached.
- The image installs exact package versions with their hashes, and CI checks them for known vulnerabilities.
- The Docker image runs as a non-root user; secrets come from environment variables.

## Quick start

```bash
docker compose up --build        # API and web app on http://localhost:8000
```

Without Docker (Python 3.11+ and PostgreSQL):

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env              # set DATABASE_URL and JWT_SECRET
alembic upgrade head
EXPENSE_DEMO=true python -m app.demo   # optional: load the demo household
uvicorn app.main:app --reload
```

With `EXPENSE_DEMO=true` the container loads the demo household at every start and the web app offers a one-click sign-in as Maya or Sam. Visitors' own households are removed after a week. For hosting, the app also accepts a Neon connection string (`NEON_URL`) plus a database name (`DEMO_DB`) in place of `DATABASE_URL`.

## Try the API

```bash
curl -X POST localhost:8000/auth/register -H 'content-type: application/json' \
  -d '{"email":"ana@example.com","password":"a long demo password","name":"Ana"}'
TOKEN=$(curl -s -X POST localhost:8000/auth/token \
  -d 'username=ana@example.com&password=a long demo password' | jq -r .access_token)
H="Authorization: Bearer $TOKEN"

curl -s localhost:8000/accounts -H "$H"                       # the starter account
curl -s -X POST localhost:8000/transactions -H "$H" -H 'content-type: application/json' \
  -d '{"account_id":1,"amount":"18.40","occurred_on":"2026-12-03","merchant":"Fresh Market"}'
curl -s -X POST localhost:8000/imports/csv -H "$H" \
  -F account_id=1 -F commit=false -F file=@statement.csv        # preview an import
curl -s localhost:8000/budgets/2026/12/status -H "$H"           # pace and warnings
curl -s localhost:8000/reports/insights -H "$H"
```

## Endpoints

| Method | Path | What it does |
| --- | --- | --- |
| POST | `/auth/register`, `/auth/token` | Create an account (with `invite_code`, joins that household), sign in |
| PUT | `/auth/password` | Change the password and end every other session |
| POST | `/auth/sign-out-everywhere` | End every session |
| GET | `/auth/me` | The signed-in user, role and household |
| GET, PUT | `/household` | Members and invites; rename, change currency (owner) |
| POST, DELETE | `/household/invites` | Invite by email with a role, or withdraw (owner) |
| POST | `/household/join` | Use an invitation with an account you already have |
| PUT, DELETE | `/household/members/{id}` | Change a role or remove someone (owner); leave (yourself) |
| GET, POST, PUT | `/accounts` | Accounts with balance, count and month-end history |
| GET, POST, PUT, DELETE | `/categories` | Income and expense categories with colours |
| GET, POST | `/transactions` | Search, filter, sort, page, totals; add income or an expense |
| GET, PUT, DELETE | `/transactions/{id}` | One transaction (deleting a transfer removes both sides) |
| GET | `/transactions/export.csv` | Everything that matches the filters, as CSV |
| POST | `/transfers` | Move money between two accounts |
| GET, POST, PUT, DELETE | `/recurring` | Recurring payments and income |
| POST | `/recurring/run` | Book everything due, once |
| GET, PUT, DELETE | `/budgets/{year}/{month}[/{category_id}]` | Budgets per month |
| GET | `/budgets/{year}/{month}/status` | Spent, left, projected month end, level |
| POST | `/imports/csv` | Preview (`commit=false`) or import a bank CSV |
| GET | `/reports/overview` | Everything the dashboard shows, in one request |
| GET | `/reports/monthly`, `/reports/cashflow`, `/reports/trend`, `/reports/insights` | Reports |
| GET | `/activity` | The household's change log |
| GET | `/health` | Liveness and database check |

## Tests

```bash
createdb expenses_test
export TEST_DATABASE_URL=postgresql+psycopg://postgres@localhost:5432/expenses_test
pytest -q
ruff check . && ruff format --check .
```

Most tests run in a transaction that's rolled back afterwards; the ones about races use real parallel connections, and one migrates a database that already has data. They cover sign-up, invitations and roles, throttled sign-in, ended sessions, isolation between households, balances through income, spending and transfers, filters and export, budget pace, cash flow with empty months, insights, recurring booking exactly once, CSV preview, import and de-duplication, and the demo data itself.

CI (`.github/workflows/ci.yml`) runs lint, the format check and the tests against a PostgreSQL service and builds the Docker image. The Demo site workflow starts the app in Docker, drives it with Playwright and publishes the screenshots to GitHub Pages.

## What I'd add next

- Bank connections through an open-banking aggregator in place of CSV files
- Splitting a shared expense between members, with who owes whom
- Email delivery, for invitations, address checks and forgotten passwords
- Multi-currency accounts with stored exchange rates
