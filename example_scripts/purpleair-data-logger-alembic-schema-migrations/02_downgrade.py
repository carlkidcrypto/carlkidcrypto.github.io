#!/usr/bin/env python3
"""Example script for: Automated Database Schema Migrations with Alembic & TimescaleDB
Source: https://carlkidcrypto.github.io/blog/purpleair-data-logger-alembic-schema-migrations.html
"""

'''add voc_index and sensor confidence index'''

from alembic import op
import sqlalchemy as sa

revision = "20261202_01"
down_revision = "20261101_01"
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.execute(
        '''
        ALTER TABLE purpleair_sensor_data
        ADD COLUMN IF NOT EXISTS voc_index REAL;
        '''
    )
    # Build index without blocking concurrent sensor inserts
    with op.get_context().autocommit_block():
        op.execute(
            '''
            CREATE INDEX CONCURRENTLY IF NOT EXISTS
            idx_purpleair_conf_time
            ON purpleair_sensor_data (confidence, time_stamp DESC);
            '''
        )

def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute(
            "DROP INDEX CONCURRENTLY IF EXISTS idx_purpleair_conf_time;"
        )
    op.execute(
        '''
        ALTER TABLE purpleair_sensor_data
        DROP COLUMN IF EXISTS voc_index;
        '''
    )
