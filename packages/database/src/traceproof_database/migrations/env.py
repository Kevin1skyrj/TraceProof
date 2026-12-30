"""Alembic environment. The caller supplies the URL; nothing is read from an ini file."""

from alembic import context
from sqlalchemy import create_engine, pool

from traceproof_database.models import Base

url = context.config.get_main_option("sqlalchemy.url")
if not url:
    raise RuntimeError("Set sqlalchemy.url; see traceproof_database.migrate")

if context.is_offline_mode():
    context.configure(url=url, target_metadata=Base.metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()
