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

    op.drop_constraint("right_holder_type_check", "right_holder", type_="check")

    # 3. Обновляем данные ДО добавления нового constraint
    op.execute("UPDATE right_holder SET type = 'LEGAL' WHERE type = 'COMPANY'")
   

    # 4. Добавляем новое ограничение
    op.create_check_constraint(
        "right_holder_type_check",
        "right_holder",
        "type IN ('INDIVIDUAL', 'LEGAL', 'UNKNOWN', 'LABEL')",
    )
    op.execute("CREATE UNIQUE INDEX right_holder_name_iin_bin_uidx ON public.right_holder USING btree (name, iin_bin) NULLS NOT DISTINCT;")


def downgrade() -> None:

    # 1. Откат constraint
    op.drop_constraint("right_holder_type_check", "right_holder", type_="check")

   
    op.execute("UPDATE right_holder SET type = 'COMPANY' WHERE type = 'LEGAL'")

    # 3. Возвращаем старое ограничение (с IP и COMPANY)
    op.create_check_constraint(
        "right_holder_type_check",
        "right_holder",
        "type IN ('INDIVIDUAL', 'COMPANY', 'IP', 'UNKNOWN', 'LABEL')",
    )

    op.drop_column("report", "payout_amount_related")
    op.drop_column("report", "payout_amount_author")
    op.execute("DROP INDEX IF EXISTS right_holder_name_iin_bin_uidx;")
    