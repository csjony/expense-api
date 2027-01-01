from pathlib import Path

from fastapi import Depends, FastAPI, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.exc import DataError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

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


MAX_BODY = 3 * 1024 * 1024  # a 2 MB bank file and its form fields
CSP = (
    "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
    "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)


@app.middleware("http")
async def limits_and_headers(request: Request, call_next) -> Response:
    size = request.headers.get("content-length", "0")
    if not size.isdigit() or int(size) > MAX_BODY:
        response: Response = JSONResponse({"detail": "That's too large"}, status_code=413)
    else:
        response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    if request.url.path not in ("/docs", "/redoc"):  # the API docs load from a CDN
        response.headers["Content-Security-Policy"] = CSP
    if "authorization" in request.headers or request.url.path.startswith("/auth"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(DataError)
def unusable_value(request: Request, error: DataError) -> JSONResponse:
    """Input the database can't hold, such as a NUL in a name, is the caller's mistake."""
    return JSONResponse({"detail": "A value is out of range or not valid text"}, status_code=422)


@app.exception_handler(StaleDataError)
def already_gone(request: Request, error: StaleDataError) -> JSONResponse:
    """Two people deleted or edited the same record at the same moment."""
    return JSONResponse({"detail": "Someone else just changed that"}, status_code=409)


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
