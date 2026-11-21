"""The case id of `cover_photo_approvals` is unique already (its constraint is an index): the extra plain index of migration 0117 is dropped so the models and the migrations describe the same schema."""

from alembic import op

revision = "0121"
down_revision = "0120"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_index("ix_cover_photo_approvals_case_id", table_name="cover_photo_approvals")


def downgrade() -> None:
    op.create_index("ix_cover_photo_approvals_case_id", "cover_photo_approvals", ["case_id"])
