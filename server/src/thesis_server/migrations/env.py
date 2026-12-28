"""Tells Alembic about the database and its tables."""

from alembic import context
from sqlalchemy import NullPool, create_engine
from thesis_server.database import address
from thesis_server.settings import get_settings
from thesis_server.tables import Base


def ours(name: str | None, type_: str, parent_names: object) -> bool:
    """The job queue looks after its own tables."""
    return not (type_ == "table" and name and name.startswith("procrastinate_"))


url = context.config.attributes.get("url") or address(get_settings().database_url, "+psycopg")
with create_engine(url, poolclass=NullPool).connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata, include_name=ours)
    with context.begin_transaction():
        context.run_migrations()
