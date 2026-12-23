"""Bind local department guidance to a reviewed source version."""

import sqlalchemy as sa
from alembic import op

revision = "0009_responsibilities"
down_revision = "0008_intelligence"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "department_responsibilities",
        sa.Column("department_id", sa.Uuid(), sa.ForeignKey("departments.id"), primary_key=True),
        sa.Column("category", sa.String(32), primary_key=True),
        sa.Column("chunk_id", sa.Uuid(), sa.ForeignKey("document_chunks.id"), nullable=False),
        sa.Column("scope", sa.String(300), nullable=False),
        sa.Column("reviewed_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("revision", sa.Uuid(), nullable=False),
    )


def downgrade():
    op.drop_table("department_responsibilities")
