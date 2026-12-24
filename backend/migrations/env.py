"""Runs migrations as the database owner, never as the web server's role."""

import os

from alembic import context
from sqlalchemy import create_engine, pool

url = os.environ["ADMIN_DATABASE_URL"].replace("postgresql://", "postgresql+psycopg://", 1)

with create_engine(url, poolclass=pool.NullPool).connect() as connection:
    context.configure(connection=connection, transactional_ddl=True)
    with context.begin_transaction():
        context.run_migrations()
