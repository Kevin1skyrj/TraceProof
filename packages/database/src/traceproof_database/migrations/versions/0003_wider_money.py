"""room for sums of large costs

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

COLUMNS = [
    ("models", "input_usd_per_million", True),
    ("models", "output_usd_per_million", True),
    ("traces", "estimated_cost_usd", True),
    ("spans", "estimated_cost_usd", True),
    ("usage_metrics", "estimated_cost_usd", False),
    ("evaluation_results", "cost_usd", True),
    ("run_outputs", "cost_usd", True),
]


def _change(old: sa.Numeric, new: sa.Numeric) -> None:
    for table, column, nullable in COLUMNS:
        op.alter_column(table, column, existing_type=old, type_=new, existing_nullable=nullable)


def upgrade() -> None:
    # More digits with the same scale: PostgreSQL does not rewrite the tables.
    _change(sa.Numeric(18, 10), sa.Numeric(28, 10))


def downgrade() -> None:
    _change(sa.Numeric(28, 10), sa.Numeric(18, 10))
