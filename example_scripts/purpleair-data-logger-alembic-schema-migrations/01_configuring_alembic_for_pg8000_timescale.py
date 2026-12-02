#!/usr/bin/env python3
"""Example script for: Automated Database Schema Migrations with Alembic & TimescaleDB
Source: https://carlkidcrypto.github.io/blog/purpleair-data-logger-alembic-schema-migrations.html
"""

import os
from alembic import context
from sqlalchemy import engine_from_config, pool

config = context.config

db_url = (
    f"postgresql+pg8000://{os.environ['DB_USER']}:"
    f"{os.environ['DB_PASSWORD']}@"
    f"{os.environ.get('DB_HOST', 'localhost')}:"
    f"{os.environ.get('DB_PORT', '5432')}/"
    f"{os.environ.get('DB_NAME', 'airquality')}"
)
config.set_main_option("sqlalchemy.url", db_url)
