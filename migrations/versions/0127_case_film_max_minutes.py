"""A case may carry its own film-length ceiling (`cases.film_max_minutes`); null keeps the configured limit."""

import sqlalchemy as sa
from alembic import op

revision = "0127"
down_revision = "0126"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("cases", sa.Column("film_max_minutes", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("cases", "film_max_minutes")
