# Expense API

A REST API for tracking expenses, setting monthly budgets per category and getting spending reports.

Built with **Python**, **FastAPI**, **PostgreSQL**, **SQLAlchemy 2.0** and **Alembic**, with JWT auth, pytest tests against a real database, Docker and GitHub Actions CI.

> Portfolio project, built with AI-assisted engineering. I designed it, reviewed every file and can walk through any part of it.

## Demo

**[Open the live app](https://spendwise-demo-4cq2.onrender.com/)**: runs on a free server that sleeps when idle, so the first visit can take about a minute. The data is made up and resets when it restarts.

**[See it working](https://csjony.github.io/expense-api/)**: screenshots taken by CI from the running app.

![A month of spending against budgets](https://csjony.github.io/expense-api/shots/month.png)

The API ships with **Spendwise**, a small web app at `/` that uses the same endpoints (no build step, plain JavaScript). The interactive API docs are at `/docs`.

With `EXPENSE_DEMO=true` the container loads one made-up person with six months of spending at every start, and the web app offers a one-click sign-in as them. Visitors' own accounts are removed after a week. For hosting, the app also accepts a Neon connection string (`NEON_URL`) plus a database name (`DEMO_DB`) in place of `DATABASE_URL`.

## Features

- Register and sign in (OAuth2 password flow, JWT bearer tokens, Argon2 password hashing)
- Categories, and expenses with amount, date, category and description
- Filter expenses by date range and category, with pagination
- Monthly budgets per category
- **Monthly report:** spent, budget and remaining per category
- **Trend report:** total per month for the last N months, including months with no spending
- Every user sees only their own data
- Interactive API docs at `/docs` (Swagger UI) and `/redoc`

## Quick start

With Docker:

```bash
docker compose up --build
```

Open http://localhost:8000/docs. Migrations run automatically when the API container starts.

Without Docker (Python 3.11+ and a running PostgreSQL):

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env              # set DATABASE_URL and JWT_SECRET
alembic upgrade head
uvicorn app.main:app --reload
```

## Try it

```bash
# Register, then sign in
curl -X POST localhost:8000/auth/register -H 'content-type: application/json' \
  -d '{"email":"demo@example.com","password":"a long demo password"}'
TOKEN=$(curl -s -X POST localhost:8000/auth/token \
  -d 'username=demo@example.com&password=a long demo password' | jq -r .access_token)

# Add a category, an expense and a budget
curl -X POST localhost:8000/categories -H "Authorization: Bearer $TOKEN" \
  -H 'content-type: application/json' -d '{"name":"Food"}'
curl -X POST localhost:8000/expenses -H "Authorization: Bearer $TOKEN" \
  -H 'content-type: application/json' \
  -d '{"amount":"18.40","spent_on":"2026-12-03","category_id":1,"description":"Groceries"}'
curl -X PUT localhost:8000/budgets/2026/12/1 -H "Authorization: Bearer $TOKEN" \
  -H 'content-type: application/json' -d '{"amount":"300"}'

# Reports
curl "localhost:8000/reports/monthly?year=2026&month=12" -H "Authorization: Bearer $TOKEN"
curl "localhost:8000/reports/trend?months=6" -H "Authorization: Bearer $TOKEN"
```

## Endpoints

| Method | Path | What it does |
| --- | --- | --- |
| POST | `/auth/register` | Create an account |
| POST | `/auth/token` | Sign in, returns a bearer token |
| GET | `/auth/me` | The signed-in user |
| GET, POST | `/categories` | List or create categories |
| DELETE | `/categories/{id}` | Delete a category (its expenses become uncategorised) |
| GET, POST | `/expenses` | List (filters: `from`, `to`, `category_id`, `limit`, `offset`) or create |
| GET, PUT, DELETE | `/expenses/{id}` | Read, replace or delete one expense |
| PUT, DELETE | `/budgets/{year}/{month}/{category_id}` | Set or remove a monthly budget |
| GET | `/budgets/{year}/{month}` | Budgets for a month |
| GET | `/reports/monthly?year=&month=` | Spent vs budget per category |
| GET | `/reports/trend?months=&until=` | Total per month |
| GET | `/health` | Liveness and database check |

## How it works

```
app/
  main.py          FastAPI app, routers, /health
  config.py        Settings from environment variables (pydantic-settings)
  db.py            Engine, session factory, one session per request
  models.py        SQLAlchemy models: users, categories, expenses, budgets
  schemas.py       Pydantic models for requests and responses (validation lives here)
  security.py      Argon2 hashing, JWT create and verify
  deps.py          get_current_user: turns the bearer token into a User
  routers/         auth, categories, expenses, budgets, reports
alembic/versions/  Database migrations
tests/             pytest, against a real PostgreSQL database
```

A request goes like this: FastAPI validates the body against a Pydantic schema, `get_current_user` checks the token and loads the user, and the route opens a database session through `get_db`. Every query filters by that user's id. The session is closed when the request ends.

### Design decisions

- **Money is `NUMERIC(12,2)` and `Decimal`, never float**, so totals don't drift by a cent. Amounts are returned as strings (`"18.40"`) to keep them exact in JSON.
- **Rules are in the database as well as the code.** Check constraints keep amounts positive and budget months on the first day. Unique constraints stop duplicate categories and budgets. Foreign keys cascade on user deletion, and set expenses to uncategorised when a category goes.
- **Reports are computed in SQL.** The monthly report groups in the database. The trend report uses `generate_series` to produce every month in the range, so months with no spending show `0` instead of disappearing.
- **Budgets use an upsert** (`INSERT … ON CONFLICT DO UPDATE`), so repeating the same `PUT` is safe.
- **An index on `(user_id, spent_on)`** matches the most common query: one user's expenses in a date range.
- **Migrations are the source of truth.** The tests build the schema by running the Alembic migrations, so a broken migration fails CI.

### Security

- Passwords are hashed with Argon2id (via `pwdlib`), the current OWASP recommendation.
- JWTs are signed with HS256. Decoding pins the algorithm and requires `sub` and `exp`. The secret must be at least 32 characters, or the app won't start.
- Sign-in gives the same answer for a wrong password and an unknown email, so emails can't be probed.
- Another user's expense or category returns `404`, the same as a missing one, so ids can't be probed either.
- Inputs are validated: email format, password length (10 to 128), currency code, amount scale, text lengths.
- The Docker image runs as a non-root user. Secrets come from environment variables, never from the code.

## Tests

The tests need PostgreSQL, because the reports use Postgres-only SQL. Point them at an empty database:

```bash
createdb expenses_test
export TEST_DATABASE_URL=postgresql+psycopg://postgres@localhost:5432/expenses_test
pytest -q
ruff check . && ruff format --check .
```

Each test runs inside a transaction that's rolled back afterwards, so tests don't affect each other. They cover sign-up and sign-in, validation, filters and pagination, data isolation between users, budgets and both reports.

CI (`.github/workflows/ci.yml`) runs lint, format check and the tests against a PostgreSQL service container, and builds the Docker image.

## What I'd add next

- Refresh tokens and token revocation, plus rate limiting on `/auth/token`
- Multi-currency expenses with stored exchange rates
- CSV import and export
- Async SQLAlchemy if the workload became I/O-heavy
- Structured logging and OpenTelemetry tracing
