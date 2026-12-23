"""households, accounts, income and transfers, recurring payments, activity log

Moves existing data across: every user gets their own household and a "Main account",
their categories and budgets move to that household, and their expenses become
transactions in that account.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-23
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


UPGRADE = """
CREATE TABLE households (
    id SERIAL PRIMARY KEY,
    name VARCHAR(80) NOT NULL,
    currency VARCHAR(3) NOT NULL DEFAULT 'EUR',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- One household per existing user, with the same id so the backfills below are simple.
INSERT INTO households (id, name, currency)
SELECT id, split_part(email, '@', 1) || '''s household', currency FROM users;
SELECT setval(pg_get_serial_sequence('households', 'id'),
              GREATEST((SELECT COALESCE(MAX(id), 0) FROM households), 1),
              (SELECT COUNT(*) > 0 FROM households));

ALTER TABLE users
    ADD COLUMN name VARCHAR(80) NOT NULL DEFAULT '',
    ADD COLUMN household_id INTEGER REFERENCES households(id) ON DELETE RESTRICT,
    ADD COLUMN role VARCHAR(10) NOT NULL DEFAULT 'owner'
        CONSTRAINT ck_user_role CHECK (role IN ('owner', 'member', 'viewer'));
UPDATE users SET household_id = id;
ALTER TABLE users ALTER COLUMN household_id SET NOT NULL, DROP COLUMN currency;
CREATE INDEX ix_users_household_id ON users (household_id);

CREATE TABLE invites (
    id SERIAL PRIMARY KEY,
    household_id INTEGER NOT NULL REFERENCES households(id) ON DELETE CASCADE,
    email VARCHAR(254) NOT NULL,
    role VARCHAR(10) NOT NULL DEFAULT 'member'
        CONSTRAINT ck_invite_role CHECK (role IN ('owner', 'member', 'viewer')),
    invited_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_invite_household_email UNIQUE (household_id, email)
);
CREATE INDEX ix_invites_email ON invites (email);

CREATE TABLE accounts (
    id SERIAL PRIMARY KEY,
    household_id INTEGER NOT NULL REFERENCES households(id) ON DELETE CASCADE,
    name VARCHAR(60) NOT NULL,
    kind VARCHAR(12) NOT NULL DEFAULT 'checking'
        CONSTRAINT ck_account_kind CHECK (kind IN ('checking', 'savings', 'credit_card', 'cash')),
    opening_balance NUMERIC(12, 2) NOT NULL DEFAULT 0,
    archived BOOLEAN NOT NULL DEFAULT false,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_account_household_name UNIQUE (household_id, name)
);
CREATE INDEX ix_accounts_household_id ON accounts (household_id);
INSERT INTO accounts (household_id, name) SELECT id, 'Main account' FROM households;

ALTER TABLE categories
    ADD COLUMN household_id INTEGER REFERENCES households(id) ON DELETE CASCADE,
    ADD COLUMN kind VARCHAR(8) NOT NULL DEFAULT 'expense'
        CONSTRAINT ck_category_kind CHECK (kind IN ('expense', 'income')),
    ADD COLUMN color VARCHAR(7) NOT NULL DEFAULT '#64748b';
UPDATE categories SET household_id = user_id;
ALTER TABLE categories
    ALTER COLUMN household_id SET NOT NULL,
    DROP CONSTRAINT uq_category_user_name,
    DROP COLUMN user_id,
    ADD CONSTRAINT uq_category_household_name UNIQUE (household_id, name);
CREATE INDEX ix_categories_household_id ON categories (household_id);

CREATE TABLE recurring_rules (
    id SERIAL PRIMARY KEY,
    household_id INTEGER NOT NULL REFERENCES households(id) ON DELETE CASCADE,
    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    category_id INTEGER REFERENCES categories(id) ON DELETE SET NULL,
    kind VARCHAR(8) NOT NULL DEFAULT 'expense'
        CONSTRAINT ck_recurring_kind CHECK (kind IN ('expense', 'income')),
    amount NUMERIC(12, 2) NOT NULL CONSTRAINT ck_recurring_amount_positive CHECK (amount > 0),
    merchant VARCHAR(80) NOT NULL,
    cadence VARCHAR(8) NOT NULL DEFAULT 'monthly'
        CONSTRAINT ck_recurring_cadence CHECK (cadence IN ('weekly', 'monthly', 'yearly')),
    next_date DATE NOT NULL,
    active BOOLEAN NOT NULL DEFAULT true
);
CREATE INDEX ix_recurring_rules_household_id ON recurring_rules (household_id);

ALTER TABLE expenses RENAME TO transactions;
ALTER TABLE transactions RENAME COLUMN spent_on TO occurred_on;
ALTER TABLE transactions RENAME CONSTRAINT ck_expense_amount_positive
    TO ck_transaction_amount_positive;
ALTER INDEX ix_expenses_category_id RENAME TO ix_transactions_category_id;
DROP INDEX ix_expenses_user_spent_on;
ALTER TABLE transactions
    ADD COLUMN household_id INTEGER REFERENCES households(id) ON DELETE CASCADE,
    ADD COLUMN account_id INTEGER REFERENCES accounts(id) ON DELETE CASCADE,
    ADD COLUMN created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    ADD COLUMN kind VARCHAR(8) NOT NULL DEFAULT 'expense'
        CONSTRAINT ck_transaction_kind CHECK (kind IN ('expense', 'income', 'transfer')),
    ADD COLUMN direction INTEGER NOT NULL DEFAULT -1
        CONSTRAINT ck_transaction_direction CHECK (direction IN (-1, 1)),
    ADD COLUMN merchant VARCHAR(80) NOT NULL DEFAULT '',
    ADD COLUMN tags VARCHAR(30)[] NOT NULL DEFAULT '{}',
    ADD COLUMN transfer_group VARCHAR(36),
    ADD COLUMN recurring_id INTEGER REFERENCES recurring_rules(id) ON DELETE SET NULL,
    ADD COLUMN import_hash VARCHAR(64),
    ADD COLUMN updated_at TIMESTAMPTZ NOT NULL DEFAULT now();
UPDATE transactions t
SET household_id = t.user_id,
    created_by = t.user_id,
    account_id = (SELECT a.id FROM accounts a WHERE a.household_id = t.user_id);
ALTER TABLE transactions
    ALTER COLUMN household_id SET NOT NULL,
    ALTER COLUMN account_id SET NOT NULL,
    DROP COLUMN user_id;
CREATE INDEX ix_transactions_household_date ON transactions (household_id, occurred_on);
CREATE INDEX ix_transactions_account_id ON transactions (account_id);
CREATE INDEX ix_transactions_transfer_group ON transactions (transfer_group);
CREATE UNIQUE INDEX uq_transactions_account_import_hash
    ON transactions (account_id, import_hash) WHERE import_hash IS NOT NULL;

ALTER TABLE budgets ADD COLUMN household_id INTEGER REFERENCES households(id) ON DELETE CASCADE;
UPDATE budgets SET household_id = user_id;
ALTER TABLE budgets
    ALTER COLUMN household_id SET NOT NULL,
    DROP CONSTRAINT uq_budget_user_category_month,
    DROP COLUMN user_id,
    ADD CONSTRAINT uq_budget_household_category_month UNIQUE (household_id, category_id, month);

CREATE TABLE audit_events (
    id SERIAL PRIMARY KEY,
    household_id INTEGER NOT NULL REFERENCES households(id) ON DELETE CASCADE,
    actor_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    action VARCHAR(40) NOT NULL,
    entity VARCHAR(20) NOT NULL,
    entity_id INTEGER,
    summary TEXT NOT NULL,
    data JSONB NOT NULL DEFAULT '{}',
    at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_audit_household_at ON audit_events (household_id, at);
"""

# Going back loses households, accounts, income, transfers and the activity log: the
# version 1 schema has nowhere to keep them. Expenses stay with the household's first owner.
DOWNGRADE = """
DROP TABLE audit_events;
DELETE FROM transactions WHERE kind <> 'expense';
ALTER TABLE transactions ADD COLUMN user_id INTEGER;
UPDATE transactions t SET user_id = (
    SELECT MIN(u.id) FROM users u WHERE u.household_id = t.household_id
);
DELETE FROM transactions WHERE user_id IS NULL;
ALTER TABLE transactions
    DROP COLUMN household_id, DROP COLUMN account_id, DROP COLUMN created_by, DROP COLUMN kind,
    DROP COLUMN direction, DROP COLUMN merchant, DROP COLUMN tags, DROP COLUMN transfer_group,
    DROP COLUMN recurring_id, DROP COLUMN import_hash, DROP COLUMN updated_at,
    ALTER COLUMN user_id SET NOT NULL,
    ADD CONSTRAINT expenses_user_id_fkey FOREIGN KEY (user_id) REFERENCES users(id)
        ON DELETE CASCADE;
ALTER TABLE transactions RENAME CONSTRAINT ck_transaction_amount_positive
    TO ck_expense_amount_positive;
ALTER INDEX ix_transactions_category_id RENAME TO ix_expenses_category_id;
ALTER TABLE transactions RENAME COLUMN occurred_on TO spent_on;
ALTER TABLE transactions RENAME TO expenses;
CREATE INDEX ix_expenses_user_spent_on ON expenses (user_id, spent_on);
DROP TABLE recurring_rules;

ALTER TABLE budgets ADD COLUMN user_id INTEGER REFERENCES users(id) ON DELETE CASCADE;
UPDATE budgets b
   SET user_id = (SELECT MIN(u.id) FROM users u WHERE u.household_id = b.household_id);
DELETE FROM budgets WHERE user_id IS NULL;
ALTER TABLE budgets
    ALTER COLUMN user_id SET NOT NULL,
    DROP CONSTRAINT uq_budget_household_category_month,
    DROP COLUMN household_id,
    ADD CONSTRAINT uq_budget_user_category_month UNIQUE (user_id, category_id, month);

ALTER TABLE categories ADD COLUMN user_id INTEGER REFERENCES users(id) ON DELETE CASCADE;
UPDATE categories c SET user_id = (
    SELECT MIN(u.id) FROM users u WHERE u.household_id = c.household_id
);
DELETE FROM categories WHERE user_id IS NULL;
ALTER TABLE categories
    ALTER COLUMN user_id SET NOT NULL,
    DROP CONSTRAINT uq_category_household_name,
    DROP COLUMN household_id, DROP COLUMN kind, DROP COLUMN color,
    ADD CONSTRAINT uq_category_user_name UNIQUE (user_id, name);
CREATE INDEX ix_categories_user_id ON categories (user_id);

DROP TABLE accounts;
DROP TABLE invites;
ALTER TABLE users ADD COLUMN currency VARCHAR(3) NOT NULL DEFAULT 'EUR';
UPDATE users u SET currency = h.currency FROM households h WHERE h.id = u.household_id;
ALTER TABLE users DROP COLUMN household_id, DROP COLUMN role, DROP COLUMN name;
DROP TABLE households;
"""


def upgrade() -> None:
    op.execute(UPGRADE)


def downgrade() -> None:
    op.execute(DOWNGRADE)
