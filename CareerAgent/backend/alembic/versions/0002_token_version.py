"""ユーザー単位で発行済みトークンを失効させるための版番号。"""

from alembic import op
import sqlalchemy as sa

revision = "0002_token_version"
down_revision = "0001_users"


def upgrade():
    op.add_column(
        "users", sa.Column("token_version", sa.Integer(), nullable=False, server_default="1")
    )


def downgrade():
    op.drop_column("users", "token_version")
