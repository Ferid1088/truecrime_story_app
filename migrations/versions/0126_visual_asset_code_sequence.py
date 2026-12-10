"""Visual asset codes come from one database sequence (`visual_asset_code_seq`), so jobs that render in parallel never take the same code."""

import sqlalchemy as sa
from alembic import op

revision = "0126"
down_revision = "0125"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    start = bind.execute(sa.text(
        "SELECT GREATEST(COALESCE(MAX(id), 0), COALESCE(MAX(substring(asset_code from '^VIS_([0-9]+)$')::int), 0)) + 1 "
        "FROM visual_assets")).scalar_one()
    op.execute(f"CREATE SEQUENCE visual_asset_code_seq START WITH {int(start)}")


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP SEQUENCE visual_asset_code_seq")
