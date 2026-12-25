"""Starting clean after practising: a request by the owner, which the nightly job carries out after
its backup. The web servers can ask for it, and can still not take anything out of the books."""

from alembic import op

revision = "clean_start"
down_revision = "several_gstins"

SCHEMA = r"""
ALTER TABLE businesses ADD COLUMN cleaned_at timestamptz;  -- what was entered before is gone
CREATE TABLE clean_starts (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id  uuid NOT NULL,
    user_id      uuid NOT NULL,
    asked_at     timestamptz NOT NULL DEFAULT now(),
    cancelled_at timestamptz,
    done_at      timestamptz,
    problem      text NOT NULL DEFAULT '',  -- why the job did not do it
    CHECK (cancelled_at IS NULL OR done_at IS NULL),
    FOREIGN KEY (business_id, user_id) REFERENCES users (business_id, id)
);
CREATE UNIQUE INDEX ON clean_starts (business_id) WHERE cancelled_at IS NULL AND done_at IS NULL;
ALTER TABLE clean_starts ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_business ON clean_starts USING (business_id = current_business());
GRANT SELECT, INSERT (business_id, user_id), UPDATE (cancelled_at) ON clean_starts TO retailerswish_app;
CREATE TRIGGER log_change AFTER INSERT OR UPDATE OR DELETE ON clean_starts FOR EACH ROW EXECUTE FUNCTION log_change();
"""


def upgrade():
    op.get_bind().connection.driver_connection.execute(SCHEMA)
