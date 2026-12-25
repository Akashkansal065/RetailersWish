"""Signing in to the GST portal through a provider, to fetch GSTR-2B without a file."""

from alembic import op

revision = "gst_portal"
down_revision = "small_extras"

SCHEMA = r"""
-- One for each GSTIN. The keys are encrypted by app/vault.py, and the portal ends a session within hours.
-- It is left out of the change history, because nobody edits it by hand.
CREATE TABLE portal_sessions (
    business_id uuid NOT NULL REFERENCES businesses (id),
    gstin       text NOT NULL,
    username    text NOT NULL,
    app_key     bytea NOT NULL,
    token       bytea,           -- empty until the code from the phone was entered
    session_key bytea,
    ends_at     timestamptz,
    PRIMARY KEY (business_id, gstin)
);
ALTER TABLE portal_sessions ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_business ON portal_sessions USING (business_id = current_business());
GRANT SELECT, INSERT, UPDATE (username, app_key, token, session_key, ends_at), DELETE ON portal_sessions TO retailerswish_app;
"""


def upgrade():
    op.get_bind().connection.driver_connection.execute(SCHEMA)
