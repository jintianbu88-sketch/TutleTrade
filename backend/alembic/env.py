from alembic import context

from app.db import Base, engine
import app.planning_db  # Register planning tables for migration checks.
import app.lifecycle_db  # Register lifecycle tables.
import app.research.scope  # Register immutable dataset scope.
import app.validation_db  # Register operations models.


if context.is_offline_mode():
    context.configure(url=engine.url, target_metadata=Base.metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
elif (supplied_connection := context.config.attributes.get("connection")) is not None:
    context.configure(connection=supplied_connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
else:
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()
