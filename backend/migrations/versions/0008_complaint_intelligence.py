"""Assigned lifecycle, reviewed priority, duplicate links, remarks and evaluation records."""

import sqlalchemy as sa
from alembic import op

revision = "0008_intelligence"
down_revision = "0007_knowledge"
branch_labels = None
depends_on = None
CURRENT = "('submitted', 'acknowledged', 'assigned', 'in_progress', 'resolved', 'closed')"
PREVIOUS = "('submitted', 'acknowledged', 'in_progress', 'resolved', 'closed')"


def status_constraints(values):
    for table, column, name in [
        ("complaints", "status", "ck_complaints_status"),
        ("complaint_status_history", "from_status", "ck_status_history_from_status"),
        ("complaint_status_history", "to_status", "ck_status_history_to_status"),
    ]:
        op.drop_constraint(name, table, type_="check")
        op.create_check_constraint(name, table, f"{column} IN {values}")


def upgrade():
    status_constraints(CURRENT)
    op.create_table(
        "analysis_suggestions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("model_name", sa.String(100), nullable=False),
        sa.Column("result", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.clock_timestamp(),
            nullable=False,
        ),
    )
    op.add_column("complaints", sa.Column("analysis_id", sa.Uuid()))
    op.create_foreign_key(
        "fk_complaints_analysis", "complaints", "analysis_suggestions", ["analysis_id"], ["id"]
    )
    op.create_check_constraint(
        "ck_assigned_department", "complaints", "status <> 'assigned' OR department_id IS NOT NULL"
    )
    op.add_column("complaints", sa.Column("approved_priority", sa.String(16)))
    op.create_check_constraint(
        "ck_complaints_priority", "complaints", "approved_priority IN ('low', 'normal', 'high')"
    )
    op.create_index("ix_complaints_owner_recent", "complaints", ["user_id", "created_at", "id"])
    op.create_index("ix_complaints_department_status", "complaints", ["department_id", "status"])
    op.create_table(
        "duplicate_links",
        sa.Column(
            "complaint_id",
            sa.Uuid(),
            sa.ForeignKey("complaints.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "related_id",
            sa.Uuid(),
            sa.ForeignKey("complaints.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("actor_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("note", sa.String(1000), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.clock_timestamp(),
            nullable=False,
        ),
        sa.CheckConstraint("complaint_id <> related_id", name="ck_duplicate_not_self"),
    )
    op.create_table(
        "complaint_comments",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "complaint_id",
            sa.Uuid(),
            sa.ForeignKey("complaints.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("actor_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("author_role", sa.String(32), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("text", sa.String(2000), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.clock_timestamp(),
            nullable=False,
        ),
    )
    op.create_index("ix_complaint_comments_complaint_id", "complaint_comments", ["complaint_id"])
    op.create_table(
        "evaluation_runs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("actor_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("result", sa.Text(), nullable=False),
        sa.Column("gold_cases", sa.Text(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.execute("""CREATE FUNCTION protect_audit_events() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'Audit events are append-only'; END; $$""")
    op.execute("""CREATE TRIGGER audit_events_append_only BEFORE UPDATE OR DELETE ON audit_events
        FOR EACH ROW EXECUTE FUNCTION protect_audit_events()""")


def downgrade():
    op.execute("""DO $$ BEGIN IF EXISTS (SELECT 1 FROM complaint_status_history
        WHERE from_status = 'assigned' OR to_status = 'assigned') OR EXISTS
        (SELECT 1 FROM complaints WHERE status = 'assigned') THEN
        RAISE EXCEPTION 'Cannot downgrade while assigned status is in use'; END IF; END $$""")
    op.execute("DROP TRIGGER audit_events_append_only ON audit_events")
    op.execute("DROP FUNCTION protect_audit_events()")
    op.drop_constraint("ck_assigned_department", "complaints", type_="check")
    op.drop_constraint("fk_complaints_analysis", "complaints", type_="foreignkey")
    op.drop_column("complaints", "analysis_id")
    for table in [
        "analysis_suggestions",
        "evaluation_runs",
        "complaint_comments",
        "duplicate_links",
    ]:
        op.drop_table(table)
    op.drop_index("ix_complaints_department_status", table_name="complaints")
    op.drop_index("ix_complaints_owner_recent", table_name="complaints")
    op.drop_constraint("ck_complaints_priority", "complaints", type_="check")
    op.drop_column("complaints", "approved_priority")
    status_constraints(PREVIOUS)
