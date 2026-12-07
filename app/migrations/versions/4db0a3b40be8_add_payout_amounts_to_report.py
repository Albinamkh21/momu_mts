"""add payout amounts to report

Revision ID: 4db0a3b40be8
Revises: 11_contract_staging_rh_fix
Create Date: 2026-12-07 15:42:55.756831

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '4db0a3b40be8'
down_revision: Union[str, Sequence[str], None] = '11_contract_staging_rh_fix'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "report",
        sa.Column(
            "payout_amount_author",
            sa.Numeric(precision=20, scale=8),
            nullable=False,
            server_default=sa.text("0.0"),
        ),
    )
    op.add_column(
        "report",
        sa.Column(
            "payout_amount_related",
            sa.Numeric(precision=20, scale=8),
            nullable=False,
            server_default=sa.text("0.0"),
        ),
    )


def downgrade() -> None:
    op.drop_column("report", "payout_amount_related")
    op.drop_column("report", "payout_amount_author")