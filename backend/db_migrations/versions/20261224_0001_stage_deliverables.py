"""Allow full contract drafts in project stage deliverables."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.mysql import LONGTEXT

revision = "20261224_0001"
down_revision = "20261124_0001"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    if bind.dialect.name != "mysql":
        return  # SQLite and unbounded VARCHAR already accept long drafts.
    column = next(c for c in sa.inspect(bind).get_columns("project_stage") if c["name"] == "deliverables")
    old = column["type"]
    if not isinstance(old, LONGTEXT):
        op.alter_column(
            "project_stage", "deliverables",
            existing_type=old, existing_nullable=column["nullable"],
            existing_comment=column.get("comment"),
            type_=LONGTEXT(charset=old.charset, collation=old.collation),
        )


def downgrade():
    # Keep the wider, backward-compatible column to avoid truncating saved drafts.
    pass
