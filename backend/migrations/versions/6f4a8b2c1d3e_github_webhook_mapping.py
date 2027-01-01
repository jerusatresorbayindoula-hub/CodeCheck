"""github webhook mapping

Revision ID: 6f4a8b2c1d3e
Revises: ec577cae72ed
Create Date: 2027-01-01
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "6f4a8b2c1d3e"
down_revision: Union[str, None] = "ec577cae72ed"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "github_webhook_mappings",
        sa.Column("repository_full_name", sa.String(length=300), nullable=False),
        sa.Column("assignment_id", sa.String(length=50), nullable=False),
        sa.Column("student_github_login", sa.String(length=100), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["assignment_id"], ["assignments.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("repository_full_name"),
    )


def downgrade() -> None:
    op.drop_table("github_webhook_mappings")
