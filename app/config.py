from functools import lru_cache

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configuration from environment variables (or a local .env file)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://expenses:expenses@localhost:5432/expenses"
    # At least 32 characters: shorter HMAC keys are easier to brute-force (RFC 7518).
    jwt_secret: str = Field(min_length=32)
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60

    # The public demo: made-up data loaded at start and a one-click sign-in (app/demo.py).
    expense_demo: bool = False
    # On Render the demo gets the Neon project's connection string and its own database name.
    neon_url: str = ""
    demo_db: str = "expenses"

    @model_validator(mode="after")
    def _database_from_neon(self) -> "Settings":
        if self.neon_url and "database_url" not in self.model_fields_set:
            self.database_url = neon_database_url(self.neon_url, self.demo_db)
        return self


def neon_database_url(neon_url: str, database: str) -> str:
    """Turns Neon's `postgresql://user:pass@host/neondb?sslmode=require` into this app's URL."""
    scheme, _, rest = neon_url.partition("://")
    location, _, query = rest.partition("?")
    host = location.rsplit("/", 1)[0]
    url = f"postgresql+psycopg://{host}/{database}"
    return f"{url}?{query}" if query else url


@lru_cache
def get_settings() -> Settings:
    return Settings()
