"""One business database per account; request scope never accepts a database path."""
from contextvars import ContextVar
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from uuid import UUID, uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from . import planning_store as store
from .research.scope import ResearchScope
from .validation_db import AccountMode

ACTIVE = ContextVar("tutle_account_engine", default=None)
DEFAULT = "default"


def current_engine(default):
    active = ACTIVE.get()
    return active if active is not None else default


@contextmanager
def select_account(engine):
    token = ACTIVE.set(engine)
    try:
        yield
    finally:
        ACTIVE.reset(token)


def database_path(engine):
    name = engine.url.database
    if engine.url.get_backend_name() != "sqlite" or not name or name == ":memory:":
        raise ValueError("需要 SQLite 文件数据库")
    return Path(name).resolve()


def directory(engine):
    path = database_path(engine)
    return path.parent / (path.name + ".accounts")


def verified_id(identity):
    try:
        return UUID(identity).hex == identity
    except ValueError:
        return False


@lru_cache(maxsize=64)
def file_engine(name):
    return create_engine(f"sqlite:///{name}")


def resolve(default, identity):
    if identity == DEFAULT:
        return default
    if not verified_id(identity):
        return None
    root = directory(default)
    path = root / (identity + ".sqlite")
    if not path.is_file() or path.is_symlink() or root.is_symlink():
        return None
    engine = file_engine(str(path))
    with Session(engine) as db:
        account = db.get(AccountMode, 1)
        if account is None or account.mode != "PAPER":
            return None
    return engine


def account_info(engine, identity):
    with Session(engine) as db:
        row = db.get(AccountMode, 1)
        return {"id": identity, "account_id": 1, "mode": row.mode, "label": row.label} if row else None


def list_accounts(default):
    result = []
    info = account_info(default, DEFAULT)
    if info:
        result.append(info)
    root = directory(default)
    if root.is_dir() and not root.is_symlink():
        for path in sorted(root.glob("*.sqlite")):
            engine = resolve(default, path.stem)
            if engine is not None:
                result.append(account_info(engine, path.stem))
    return result


def create_paper(default, label):
    identity = uuid4().hex
    root = directory(default)
    root.mkdir(mode=0o700, exist_ok=True)
    if root.is_symlink():
        raise ValueError("账户目录必须是本地目录")
    temporary = root / (identity + ".initializing")
    target = root / (identity + ".sqlite")
    temporary.touch(mode=0o600, exist_ok=False)
    engine = create_engine(f"sqlite:///{temporary}")
    backend = Path(__file__).resolve().parents[1]
    config = Config(str(backend / "alembic.ini"))
    try:
        with engine.connect() as conn:
            config.attributes["connection"] = conn
            command.upgrade(config, "head")
        with store.write(engine, store.now_utc) as (db, now):
            db.get(ResearchScope, 1).kind = "simulation"
            row = db.get(AccountMode, 1)
            row.mode, row.label = "PAPER", label
            store.audit(db, "CREATE_PAPER_ACCOUNT", "account", 1, {"label": label}, now)
    except Exception:
        engine.dispose()
        temporary.unlink(missing_ok=True)
        raise
    engine.dispose()
    temporary.rename(target)
    return account_info(file_engine(str(target)), identity)


def classify_fill(db, fact):
    mode = db.get(AccountMode, 1)
    if mode is None or mode.mode == "TEST":
        return fact
    if mode.mode == "LIVE":
        value = fact.source.strip().casefold()
        if value.startswith(("synthetic", "test", "paper", "simulation", "simulator", "replay", "backtest")):
            raise ValueError("LIVE 账户只接受用户据券商事实录入的成交")
        return fact
    if mode.mode != "PAPER":
        raise ValueError("回放成交仅可由回放引擎写入")
    return fact.model_copy(update={"source": "paper:" + fact.source.removeprefix("paper:")[:74]})
