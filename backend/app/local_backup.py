"""Managed production backups. All payload snapshots use SQLite's online backup."""
from datetime import UTC, date, datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory
from uuid import uuid4

from .version import APPLICATION_VERSION

SCHEMAS = {
    "0001": {"market_cache"}, "0002": {"accounts", "plans", "market_cache"},
    "0003": {"executions", "trades", "account_snapshots"},
    "0004": {"research_scope", "trades"}, "0005": {"account_mode", "daily_job_runs", "backup_records", "trades"},
}
REPLAY_SCHEMA = {"replay_sessions"}
RETENTION = {"daily": 30, "weekly": 12, "monthly": 12}


def managed_root():
    return Path(os.environ["TUTLE_MANAGED_ROOT"]) if os.environ.get("TUTLE_MANAGED_ROOT") else None


def digest(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def inspect_database(path, *, replay=False):
    with sqlite3.connect(path.resolve(strict=True).as_uri()+"?mode=ro", uri=True) as db:
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("SQLite 完整性或外键检查失败")
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if replay:
            if not REPLAY_SCHEMA.issubset(tables):
                raise ValueError("回放数据库表缺失")
            return {"revision": "replay/1"}
        if "alembic_version" not in tables:
            raise ValueError("找不到 Alembic 版本")
        revisions = db.execute("SELECT version_num FROM alembic_version").fetchall()
        if len(revisions) != 1 or revisions[0][0] not in SCHEMAS:
            raise ValueError("不兼容的数据库迁移版本")
        revision = revisions[0][0]
        needed = set().union(*(SCHEMAS[key] for key in SCHEMAS if key <= revision))
        if not needed.issubset(tables):
            raise ValueError("数据库表结构与迁移版本不一致")
        profiles = [row[0] for row in db.execute("SELECT id FROM risk_profiles ORDER BY id")] if "risk_profiles" in tables else []
        mode = db.execute("SELECT mode FROM account_mode WHERE account_id=1").fetchone() if "account_mode" in tables else None
        return {"revision": revision, "risk_versions": profiles, "mode": mode[0] if mode else None}


def sqlite_copy(source, target):
    target.touch(mode=0o600, exist_ok=False)
    with sqlite3.connect(source.resolve(strict=True).as_uri()+"?mode=ro", uri=True) as reader, sqlite3.connect(target) as writer:
        reader.backup(writer)


def sources(root):
    primary = root/"data"/"tutletrade.sqlite"
    sibling = primary.parent/(primary.name+".accounts")
    replay = primary.parent/(primary.name+".replays.sqlite")
    paths = [primary, replay, *sorted(sibling.glob("*.sqlite"))]
    selected = []
    for path in paths:
        if path.is_file():
            if path.resolve() != path.absolute():
                raise ValueError("数据路径包含符号链接，拒绝自动备份")
            selected.append(path)
    return selected


def bundle(root, category="manual", *, files=None, now=None):
    now = now or datetime.now(UTC)
    candidates = sources(root) if files is None else list(files)
    if not candidates:
        return None
    if category not in {*RETENTION, "manual", "pre-migration", "pre-restore", "pre-correction", "pre-update"}:
        raise ValueError("未知备份类别")
    destination = root/"backups"/category
    destination.mkdir(parents=True, exist_ok=True, mode=0o700)
    identity = now.strftime("%Y%m%dT%H%M%S")+"-"+uuid4().hex[:12]
    with TemporaryDirectory(dir=destination, prefix=".writing-") as temporary:
        working = Path(temporary)/"bundle"
        working.mkdir(mode=0o700)
        items = []
        for source in candidates:
            relative = source.relative_to(root/"data")
            target = working/"files"/relative
            target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            sqlite_copy(source, target)
            metadata = inspect_database(target, replay=relative.name.endswith(".replays.sqlite"))
            items.append({"path": relative.as_posix(), "sha256": digest(target), **metadata})
        manifest = {"format": 1, "application": APPLICATION_VERSION, "category": category,
                    "created_at": now.isoformat(), "files": items}
        (working/"manifest.json").write_text(json.dumps(manifest, indent=2)+"\n")
        final = destination/identity
        working.rename(final)
    if category in RETENTION:
        completed = sorted((p for p in destination.iterdir() if p.is_dir() and not p.is_symlink()
                            and not p.name.startswith(".") and (p/"manifest.json").is_file()), reverse=True)
        for old in completed[RETENTION[category]:]:
            shutil.rmtree(old)
    return final


def validated_bundle(folder):
    manifest = json.loads((folder/"manifest.json").read_text())
    if manifest.get("format") != 1 or not manifest.get("files"):
        raise ValueError("无法识别备份清单")
    result = {}
    for item in manifest["files"]:
        relative = Path(item["path"])
        parts = relative.parts
        primary = len(parts) == 1 and relative.name in {"tutletrade.sqlite","tutletrade.sqlite.replays.sqlite"}
        paper = (len(parts) == 2 and parts[0] == "tutletrade.sqlite.accounts"
                 and relative.name.endswith(".sqlite") and relative.stem.isascii()
                 and len(relative.stem)==32 and all(c in "0123456789abcdef" for c in relative.stem))
        source = folder/"files"/relative
        if not (primary or paper) or relative in result or source.resolve()!=source.absolute():
            raise ValueError("备份文件路径无效")
        metadata = inspect_database(source, replay=source.name.endswith(".replays.sqlite"))
        if digest(source) != item["sha256"] or metadata["revision"] != item["revision"] or metadata.get("mode") != item.get("mode"):
            raise ValueError("备份校验值、账号模式或数据库版本不一致")
        result[relative] = source
    return result


def auto_after_snapshot(root, database, day):
    """At most one set per successful Shanghai session and account, including week/month rollups."""
    session = date.fromisoformat(day)
    year, week, _ = session.isocalendar()
    identity = hashlib.sha256(os.fsencode(database)).hexdigest()[:20]
    markers = root/"runtime"/"backup-markers"
    markers.mkdir(parents=True, exist_ok=True, mode=0o700)
    for category, period in (("daily", day), ("weekly", f"{year}-{week:02d}"), ("monthly", day[:7])):
        marker = markers/f"{identity}-{category}-{period}"
        try:
            marker.touch(mode=0o600, exist_ok=False)
        except FileExistsError:
            continue
        try:
            bundle(root, category, files=[database])
        except Exception:
            marker.unlink(missing_ok=True)
            raise
