"""Build and verify immutable standalone bundles in account-specific directories."""
from datetime import UTC, datetime
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from uuid import uuid4

from sqlalchemy.orm import Session

from scripts.backup_book import copy_book
from .account_scope import database_path, verified_id
from .validation_db import BackupRecord

from .version import APPLICATION_VERSION
DATABASE_REVISION="0005"


def sha(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle,"sha256").hexdigest()


def metadata(path):
    with sqlite3.connect(path.as_uri()+"?mode=ro",uri=True) as db:
        revision=db.execute("SELECT version_num FROM alembic_version").fetchone()[0]
        mode=db.execute("SELECT mode FROM account_mode WHERE account_id=1").fetchone()[0]
        profiles=[row[0] for row in db.execute("SELECT id FROM risk_profiles ORDER BY id")]
        policies=[row[0] for row in db.execute("SELECT DISTINCT json_extract(data,'$.first_plan.strategy_version') FROM trades")
                  if row[0]]
        return {"database_revision":revision,"account_mode":mode,"risk_profile_versions":profiles,
                "strategy_versions":sorted(policies),"research_storage":"trades, executions, account_snapshots, research_scope"}


def root(engine):
    path=database_path(engine)
    return path.parent/(path.name+".backups")


def make_backup(engine, *, record=True):
    origin=database_path(engine)
    directory=root(engine)
    directory.mkdir(mode=0o700,exist_ok=True)
    identity=uuid4().hex
    with TemporaryDirectory(prefix=".snapshot-",dir=directory) as temporary:
        folder=Path(temporary)/"bundle"
        folder.mkdir(mode=0o700)
        target=folder/"account.sqlite"
        copy_book(origin,target)
        now=datetime.now(UTC).isoformat()
        manifest={"id":identity,"created_at":now,"app_version":APPLICATION_VERSION,
                  "sha256":sha(target),**metadata(target)}
        (folder/"manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2))
        folder.rename(directory/identity)
    if record:
        with Session(engine) as db:
            db.add(BackupRecord(id=identity,created_at=now,digest=manifest["sha256"],revision=manifest["database_revision"]))
            db.commit()
    return manifest


def restore_backup(engine, identity):
    if not verified_id(identity):
        raise ValueError("备份标识无效")
    directory=root(engine)
    folder=directory/identity
    path=folder/"account.sqlite"
    if folder.is_symlink() or path.is_symlink() or not path.is_file():
        raise FileNotFoundError(identity)
    manifest=json.loads((folder/"manifest.json").read_text())
    if sha(path)!=manifest["sha256"]:
        raise ValueError("备份校验值不符")
    if metadata(path)["database_revision"]!=DATABASE_REVISION or manifest["database_revision"]!=DATABASE_REVISION:
        raise ValueError("备份迁移版本与应用不匹配")
    target=directory/f"restored-{identity}.sqlite"
    copy_book(path,target)
    return {"backup_id":identity,"restored":True,"file":target.name,
            "activated":False,"database_revision":DATABASE_REVISION,"account_mode":manifest["account_mode"]}
