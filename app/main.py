from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import get_db
from app.routers import auth, budgets, categories, demo, expenses, reports

app = FastAPI(
    title="Expense API",
    description="Track expenses, set monthly budgets per category and get spending reports.",
    version="0.1.0",
)

for router in (
    auth.router,
    categories.router,
    expenses.router,
    budgets.router,
    reports.router,
    demo.router,
):
    app.include_router(router)


@app.get("/health", tags=["health"])
def health(db: Session = Depends(get_db)) -> dict[str, str]:
    """Liveness and database check, for Docker and load balancers."""
    db.execute(text("SELECT 1"))
    return {"status": "ok"}


# A small web app on top of the API, so people can try it in a browser.
STATIC = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/", include_in_schema=False)
def web_app() -> FileResponse:
    return FileResponse(STATIC / "index.html")
