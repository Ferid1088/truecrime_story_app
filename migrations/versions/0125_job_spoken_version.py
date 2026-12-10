"""A documentary job can carry the finished spoken version it uses instead of adapting one: `documentary_jobs.spoken_version_id`."""

import sqlalchemy as sa
from alembic import op

revision = "0125"
down_revision = "0124"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("documentary_jobs", sa.Column("spoken_version_id", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("documentary_jobs", "spoken_version_id")
