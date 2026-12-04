"""create shop table

Revision ID: 8584e18b95f7
Revises: f5edfecdc839
Create Date: 2026-12-04

注：原迁移在 shop 表已由测试 create_all 建好时被 autogenerate 出空脚本
（upgrade/downgrade 都是 pass）；这里改写为显式 create_table，保证空库可迁移。
"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "8584e18b95f7"
down_revision = "f5edfecdc839"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """创建 shop 表（商铺详情缓存的数据源）。"""
    op.create_table(
        "shop",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("type_id", sa.Integer(), nullable=True),
        sa.Column("address", sa.String(length=255), nullable=True),
        sa.Column("x", sa.Float(), nullable=True),
        sa.Column("y", sa.Float(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_shop_type_id", "shop", ["type_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_shop_type_id", table_name="shop")
    op.drop_table("shop")
