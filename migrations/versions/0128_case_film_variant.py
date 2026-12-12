"""A case's film variant (`cases.film_variant`): "with_opening" (hook, logo and the film) or "story_only" (the film without the opening block and the logo at its start). Existing cases keep the first."""

import sqlalchemy as sa
from alembic import op

revision = "0128"
down_revision = "0127"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("cases", sa.Column("film_variant", sa.String(20), nullable=False, server_default="with_opening"))


def downgrade() -> None:
    op.drop_column("cases", "film_variant")
