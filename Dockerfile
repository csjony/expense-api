FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /srv

# Exact versions with their hashes, so a build today and one next year install the same code.
COPY requirements.lock ./
RUN pip install --require-hashes -r requirements.lock
COPY pyproject.toml ./
COPY app ./app
RUN pip install --no-deps .

COPY alembic ./alembic
COPY alembic.ini ./

# Don't run as root inside the container.
RUN useradd --create-home api
USER api

EXPOSE 8000
# Apply migrations, load the demo data when EXPENSE_DEMO=true, then start the server
# on $PORT (set by Render) or 8000.
CMD ["sh", "-c", "alembic upgrade head && if [ \"$EXPENSE_DEMO\" = true ]; then python -m app.demo; fi && exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
