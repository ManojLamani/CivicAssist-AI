"""Add an optional department assignment to complaints."""

import sqlalchemy as sa
from alembic import op

revision = "0005_department"
down_revision = "0004_status_history"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("complaints", sa.Column("department_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_complaints_department", "complaints", "departments", ["department_id"], ["id"]
    )
    op.create_index("ix_complaints_department_id", "complaints", ["department_id"])


def downgrade():
    op.drop_index("ix_complaints_department_id", table_name="complaints")
    op.drop_constraint("fk_complaints_department", "complaints", type_="foreignkey")
    op.drop_column("complaints", "department_id")
