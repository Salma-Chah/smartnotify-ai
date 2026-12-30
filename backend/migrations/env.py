from alembic import context

from app.db import database_path, sqlite_engine
from app.models import Base, UtcDateTime


def render_item(kind, value, _context):
    if kind == "type" and isinstance(value, UtcDateTime):
        return "sa.DateTime()"
    return False


if context.is_offline_mode():
    raise RuntimeError("Exécuter les migrations SQLite en mode connecté.")

engine = context.config.attributes.get("engine")
own_engine = engine is None
if own_engine:
    path = database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    engine = sqlite_engine(path)

try:
    with engine.begin() as connection:
        # SQLite en mode hérité ne commence pas de transaction sur une instruction DDL.
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        context.configure(
            connection=connection,
            target_metadata=Base.metadata,
            render_as_batch=True,
            render_item=render_item,
        )
        context.run_migrations()
finally:
    if own_engine:
        engine.dispose()
