"""A case carries the narrative style of its English story: `cases.narrative_style` (the cases made before styles existed are "documentary")."""

import sqlalchemy as sa
from alembic import op

revision = "0124"
down_revision = "0123"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("cases", sa.Column("narrative_style", sa.String(30), nullable=False, server_default="documentary"))


def downgrade() -> None:
    op.drop_column("cases", "narrative_style")
