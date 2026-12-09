"""widen operator_feedback.verdict to fit confirm_root_cause

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-09 17:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("operator_feedback", "verdict", type_=sa.String(24), existing_type=sa.String(16))


def downgrade() -> None:
    op.alter_column("operator_feedback", "verdict", type_=sa.String(16), existing_type=sa.String(24))
