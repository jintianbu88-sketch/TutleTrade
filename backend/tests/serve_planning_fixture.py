"""Run a loopback-only synthetic server with a fresh migrated SQLite database."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn
from alembic import command
from alembic.config import Config

def main():
    with TemporaryDirectory(prefix="tutle-e2e-") as directory:
        path = Path(directory) / "synthetic.sqlite"
        os.environ["TUTLE_RESEARCH_KIND"] = "test"
        os.environ["DATABASE_URL"] = f"sqlite:///{path}"
        from app.db import engine
        if engine.url.database != str(path):
            raise RuntimeError("Synthetic server requires its own temporary database")
        command.upgrade(Config("alembic.ini"), "head")
        from app import main as app_main, planning_store
        from tests.planning_fixture import NOW, Synthetic, market_dependency, seed

        provider = Synthetic()
        provider.chart = True
        planning_store.now_utc = lambda: NOW
        with planning_store.write(app_main.engine, planning_store.now_utc) as (db, _):
            seed(db)
        dependency = market_dependency(app_main.engine, provider, lambda: NOW)
        app_main.app.dependency_overrides[app_main.market_service] = dependency
        app_main.app.dependency_overrides[app_main.lifecycle_market_service] = dependency

        # The real application never installs synthetic reference metadata.
        from app import account_scope
        create_paper = account_scope.create_paper
        def synthetic_paper(default, label):
            account = create_paper(default, label)
            selected = account_scope.resolve(default, account["id"])
            with planning_store.write(selected, planning_store.now_utc) as (db, _):
                seed(db)
            return account
        account_scope.create_paper = synthetic_paper
        uvicorn.run(app_main.app, host="127.0.0.1", port=8766, access_log=False)


if __name__ == "__main__":
    main()
