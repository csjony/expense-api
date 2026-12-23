from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import get_db
from app.routers import (
    accounts,
    activity,
    auth,
    budgets,
    categories,
    demo,
    household,
    imports,
    recurring,
    reports,
    transactions,
)

app = FastAPI(
    title="Spendwise API",
    description=(
        "Household money tracking: accounts, income, spending and transfers, budgets with "
        "pace alerts, recurring payments, bank CSV import, insights and an activity log. "
        "Every request is scoped to the caller's household; viewers can read, not write."
    ),
    version="2.0.0",
)

for router in (
    auth.router,
    household.router,
    accounts.router,
    categories.router,
    transactions.router,
    recurring.router,
    budgets.router,
    imports.router,
    reports.router,
    activity.router,
    demo.router,
):
    app.include_router(router)


@app.get("/health", tags=["health"])
def health(db: Session = Depends(get_db)) -> dict[str, str]:
    """Liveness and database check, for Docker and load balancers."""
    db.execute(text("SELECT 1"))
    return {"status": "ok"}


# The web app on top of the API, so people can try it in a browser.
STATIC = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/", include_in_schema=False)
def web_app() -> FileResponse:
    return FileResponse(STATIC / "index.html")
