"""Money that is planned, for the cash forecast."""

from alembic import op

revision = "cash_plans"
down_revision = "approvals"

SCHEMA = r"""
-- Money that the forecast cannot know from elsewhere, such as a loan instalment.
CREATE TABLE cash_plans (
    id          uuid PRIMARY KEY,
    business_id uuid NOT NULL REFERENCES businesses (id),
    name        text NOT NULL CHECK (name <> ''),
    day         date NOT NULL,
    monthly     boolean NOT NULL DEFAULT false,
    amount      bigint NOT NULL CHECK (amount <> 0)  -- money in is positive
);
GRANT SELECT, INSERT, UPDATE (name, day, monthly, amount), DELETE ON cash_plans TO retailerswish_app;
"""


def upgrade():
    run = op.get_bind().connection.driver_connection.execute
    run(SCHEMA)
    run("ALTER TABLE cash_plans ENABLE ROW LEVEL SECURITY")
    run("CREATE POLICY own_business ON cash_plans USING (business_id = current_business())")
    run("CREATE TRIGGER log_change AFTER INSERT OR UPDATE OR DELETE ON cash_plans "
        "FOR EACH ROW EXECUTE FUNCTION log_change()")
