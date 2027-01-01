"""invitation codes, sessions that can be ended, sign-in throttling, a rule's own day

Revision ID: 0003
Revises: 0002
Create Date: 2027-01-02
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


UPGRADE = """
-- Joining a household used to need only the invited email, which nobody checks belongs to
-- the person typing it. It now needs the code from the invitation. Old invitations have no
-- code to give, so they are withdrawn and have to be sent again.
DELETE FROM invites;
ALTER TABLE invites
    ADD COLUMN code_hash VARCHAR(64) NOT NULL,
    ADD COLUMN expires_at TIMESTAMPTZ NOT NULL,
    ADD CONSTRAINT uq_invite_code UNIQUE (code_hash);

-- Every token carries this number; raising it ends all of a person's sessions.
ALTER TABLE users ADD COLUMN session_version INTEGER NOT NULL DEFAULT 1;

CREATE TABLE sign_in_failures (
    id BIGSERIAL PRIMARY KEY,
    email_hash VARCHAR(64) NOT NULL,
    at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_sign_in_failures ON sign_in_failures (email_hash, at);

-- The day a monthly or yearly rule belongs to. next_date alone forgets it: a rule on the
-- 31st that has just been booked in April only knows about the 30th. Rules that already
-- slipped get their day back from the payments they made.
ALTER TABLE recurring_rules ADD COLUMN day_of_month INTEGER;
UPDATE recurring_rules r SET day_of_month = GREATEST(
    extract(day FROM r.next_date),
    (SELECT max(extract(day FROM t.occurred_on)) FROM transactions t
      WHERE t.recurring_id = r.id AND r.cadence <> 'weekly'));
ALTER TABLE recurring_rules
    ALTER COLUMN day_of_month SET NOT NULL,
    ADD CONSTRAINT ck_recurring_day CHECK (day_of_month BETWEEN 1 AND 31);
"""

DOWNGRADE = """
ALTER TABLE recurring_rules DROP COLUMN day_of_month;
DROP TABLE sign_in_failures;
ALTER TABLE users DROP COLUMN session_version;
ALTER TABLE invites DROP COLUMN code_hash, DROP COLUMN expires_at;
"""


def upgrade() -> None:
    op.execute(UPGRADE)


def downgrade() -> None:
    op.execute(DOWNGRADE)
