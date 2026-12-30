"""记录访客每日获准提问次数"""

from alembic import op
import sqlalchemy as sa

revision = "81def6a7c3bd"
down_revision = "9c334119d1f9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "visitor_daily_requests",
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("ip", sa.String(39), nullable=False),
        sa.Column("accepted", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("day", "ip"),
        sa.CheckConstraint("accepted >= 0", name="ck_visitor_daily_accepted"),
    )


def downgrade() -> None:
    op.drop_table("visitor_daily_requests")
