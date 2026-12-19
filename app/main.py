from fastapi import Depends, FastAPI
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import get_db
from app.routers import auth, budgets, categories, expenses, reports

app = FastAPI(
    title="Expense API",
    description="Track expenses, set monthly budgets per category and get spending reports.",
    version="0.1.0",
)

for router in (auth.router, categories.router, expenses.router, budgets.router, reports.router):
    app.include_router(router)


@app.get("/health", tags=["health"])
def health(db: Session = Depends(get_db)) -> dict[str, str]:
    """Liveness and database check, for Docker and load balancers."""
    db.execute(text("SELECT 1"))
    return {"status": "ok"}
