"""add_unknown_and_label_to_right_holder_type

Revision ID: <ваш_id>
Revises: <предыдущая_ревизия>
Create Date: 2026-03-30 ...
"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = '11_contract_staging_rh_fix'
down_revision = '97b62d5ca731'
branch_labels = None
depends_on = None

def upgrade() -> None:

    op.execute("""
        ALTER TABLE right_holder
        ALTER COLUMN phone TYPE VARCHAR(100);
    """)

    op.execute("""
        ALTER TABLE contract
            ADD COLUMN IF NOT EXISTS comments VARCHAR(255),
            ADD COLUMN IF NOT EXISTS auto_renewal BOOLEAN NOT NULL DEFAULT FALSE;
    """)

    op.execute("""
        ALTER TABLE contract
            DROP CONSTRAINT IF EXISTS contract_status_check;
    """)

    op.execute("""
        ALTER TABLE contract
            ADD CONSTRAINT contract_status_check
            CHECK (status::text = ANY (ARRAY['DRAFT', 'ACTIVE', 'TERMINATED', 'NEEDS_REVIEW']::text[]));
    """)

    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_track_right_contract_id "
        "ON track_right (contract_id);"
    )

    # Удаляем возможные старые ограничения/индексы по name/inn
    op.execute("ALTER TABLE right_holder DROP CONSTRAINT IF EXISTS right_holder_name_key")
    op.execute("ALTER TABLE right_holder DROP CONSTRAINT IF EXISTS right_holder_name")
    op.execute("ALTER TABLE right_holder DROP CONSTRAINT IF EXISTS right_holder_inn_key")

    # Создаем новые частичные уникальные индексы
    op.create_index(
        'right_holder_iin_bin_idx',
        'right_holder',
        ['iin_bin'],
        unique=True,
        postgresql_where=sa.text('iin_bin IS NOT NULL')
    )
    op.create_index(
        'right_holder_name_no_iin_idx',
        'right_holder',
        ['name'],
        unique=True,
        postgresql_where=sa.text('iin_bin IS NULL')
    )


    op.execute("ALTER TABLE right_holder DROP CONSTRAINT IF EXISTS right_holder_type_check;")

    # Создаем новое ограничение с учетом UNKNOWN и LABEL
    op.create_check_constraint(
        'right_holder_type_check',
        'right_holder',
        "type IN ('INDIVIDUAL', 'COMPANY', 'IP', 'UNKNOWN', 'LABEL')"
    )

    # Переводим старые пустые значения в UNKNOWN
    op.execute("UPDATE right_holder SET type = 'UNKNOWN' WHERE type IS NULL;")

    
    # Создаем итоговую таблицу staging_contract и индексы
    op.execute("""
        CREATE TABLE IF NOT EXISTS staging_contract (
            id                 BIGSERIAL PRIMARY KEY,
            contract_number    INT,
            agent_name         TEXT,
            comments           TEXT,
            contract_raw_no    TEXT,
            signed_date        TEXT,
            valid_until        TEXT,
            contact            TEXT,
            email              TEXT,
            upload_id          UUID,
            user_id            INT,
            created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
            contract_type      TEXT,
            right_holder_id    BIGINT,
            valid_from_parsed  DATE,
            valid_until_parsed DATE,
            auto_renewal       BOOLEAN NOT NULL DEFAULT FALSE,
            phone              VARCHAR(100)
        );
    """)

    op.execute("""
        CREATE INDEX IF NOT EXISTS idx_staging_contract_upload_id
            ON staging_contract (upload_id);
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS idx_staging_contract_contract_number
            ON staging_contract (contract_number);
    """)

    op.drop_constraint('contract_annex_contract_id_fkey', 'contract_annex', type_='foreignkey')
    op.create_foreign_key(
        'contract_annex_contract_id_fkey',
        'contract_annex',
        'contract',
        ['contract_id'],
        ['id'],
        ondelete='CASCADE'
    )

    # Обновляем FK для строк приложений (contract_annex_items -> contract_annex)
    op.drop_constraint('contract_annex_items_annex_id_fkey', 'contract_annex_items', type_='foreignkey')
    op.create_foreign_key(
        'contract_annex_items_annex_id_fkey',
        'contract_annex_items',
        'contract_annex',
        ['annex_id'],
        ['id'],
        ondelete='CASCADE'
    )
    op.add_column('contract', sa.Column('file_path', sa.String(length=500), nullable=True))
    op.add_column('contract', sa.Column('file_name', sa.String(length=255), nullable=True))


def downgrade() -> None:


    op.execute("""
        ALTER TABLE contract
            DROP COLUMN IF EXISTS auto_renewal,
            DROP COLUMN IF EXISTS comments;
    """)
   

    op.drop_column('contract', 'file_name')
    op.drop_column('contract', 'file_path')

    op.drop_constraint('contract_annex_items_annex_id_fkey', 'contract_annex_items', type_='foreignkey')
    op.create_foreign_key(
        'contract_annex_items_annex_id_fkey',
        'contract_annex_items',
        'contract_annex',
        ['annex_id'],
        ['id']
    )

    op.drop_constraint('contract_annex_contract_id_fkey', 'contract_annex', type_='foreignkey')
    op.create_foreign_key(
        'contract_annex_contract_id_fkey',
        'contract_annex',
        'contract',
        ['contract_id'],
        ['id']
    )

    op.execute("DROP INDEX IF EXISTS idx_staging_contract_contract_number;")
    op.execute("DROP INDEX IF EXISTS idx_staging_contract_upload_id;")
    op.execute("DROP TABLE IF EXISTS staging_contract;")

 
    op.execute("UPDATE right_holder SET type = NULL WHERE type = 'UNKNOWN';")

    op.drop_index('right_holder_name_no_iin_idx', table_name='right_holder')
    op.drop_index('right_holder_iin_bin_idx', table_name='right_holder')

    op.execute("DROP INDEX IF EXISTS idx_track_right_contract_id;")