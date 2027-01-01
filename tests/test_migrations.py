"""Migrations run on a database that already has data in it, not only on an empty one."""

import pytest
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from alembic import command
from tests.conftest import TEST_DATABASE_URL


@pytest.fixture
def old_database():
    url = make_url(TEST_DATABASE_URL)
    admin = create_engine(url, isolation_level="AUTOCOMMIT")
    name = f"{url.database}_migration"
    with admin.connect() as connection:
        connection.execute(text(f'DROP DATABASE IF EXISTS "{name}"'))
        connection.execute(text(f'CREATE DATABASE "{name}"'))
    target = url.set(database=name)
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", target.render_as_string(hide_password=False))
    engine = create_engine(target)
    yield engine, config
    engine.dispose()
    with admin.connect() as connection:
        connection.execute(text(f'DROP DATABASE "{name}"'))
    admin.dispose()


def test_0003_gives_slipped_rules_their_day_back(old_database):
    engine, config = old_database
    command.upgrade(config, "0002")
    with engine.begin() as db:
        db.execute(
            text("""
            INSERT INTO households (name) VALUES ('Home');
            INSERT INTO users (email, password_hash, household_id) VALUES ('a@b.example', 'x', 1);
            INSERT INTO accounts (household_id, name) VALUES (1, 'Main');
            INSERT INTO invites (household_id, email) VALUES (1, 'c@d.example');
            -- On the 31st from January; after April's booking it only remembered the 30th.
            INSERT INTO recurring_rules (household_id, account_id, amount, merchant, next_date)
                VALUES (1, 1, 900, 'Rent', '2026-05-30'), (1, 1, 5, 'Music', '2026-05-12');
            INSERT INTO transactions
                (household_id, account_id, amount, occurred_on, recurring_id, description)
                VALUES (1, 1, 900, '2026-03-31', 1, ''),
                    (1, 1, 900, '2026-04-30', 1, '');
            """)
        )
    command.upgrade(config, "head")
    with engine.connect() as db:
        days = db.execute(text("SELECT day_of_month FROM recurring_rules ORDER BY id")).scalars()
        assert list(days) == [31, 12]
        # An invitation without a code can't be used, so it has to be sent again.
        assert db.scalar(text("SELECT count(*) FROM invites")) == 0
    command.downgrade(config, "0002")
