"""create user table

Revision ID: d45b3aec0cea
Revises:
Create Date: 2026-12-04

注：原迁移是在"user 表已被 Day2 手工 SQL 建好"的库上 autogenerate 的，
只包含 ALTER；这里改写为显式 create_table，保证空库可完整迁移。
"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "d45b3aec0cea"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    """创建 user 表（手机号唯一 + bcrypt 哈希）。"""
    op.create_table(
        "user",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("phone", sa.String(length=20), nullable=False),
        sa.Column("nickname", sa.String(length=50), nullable=True),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_user_phone", "user", ["phone"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_user_phone", table_name="user")
    op.drop_table("user")
