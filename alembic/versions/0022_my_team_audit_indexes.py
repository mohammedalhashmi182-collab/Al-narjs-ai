"""Index the internal team's durable task and evidence lookups."""
from alembic import op
from sqlalchemy import inspect

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade():
    # The November private review used the same 0021 revision as the later
    # upstream pipeline migration. Restore its tables on a reused review DB.
    schema = inspect(op.get_bind())
    tables = set(schema.get_table_names())
    if not {"market_opportunities", "pipeline_events", "suppression_entries"} <= tables:
        if "ix_audit_action_resource" in {index["name"] for index in schema.get_indexes("audit_logs")}:
            op.get_context().script.get_revision(down_revision).module.upgrade()
    op.create_index("ix_audit_action_resource", "audit_logs", ["action", "resource_id"], if_not_exists=True)
    op.create_index("ix_audit_action_created", "audit_logs", ["action", "created_at"], if_not_exists=True)


def downgrade():
    op.drop_index("ix_audit_action_created", table_name="audit_logs", if_exists=True)
    op.drop_index("ix_audit_action_resource", table_name="audit_logs", if_exists=True)
