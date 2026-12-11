from alembic import context

from app.db import Base, engine
import app.planning_db  # Register planning tables for migration checks.
import app.lifecycle_db  # Register lifecycle tables.
import app.research.scope  # Register immutable dataset scope.


if context.is_offline_mode():
    context.configure(url=engine.url, target_metadata=Base.metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()
