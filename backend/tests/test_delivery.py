"""Deployment acceptance tests. Use temporary databases and never modify the active installation."""
from datetime import UTC, datetime, timedelta
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import shutil
import subprocess

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app import planning_store as store
from app.lifecycle_db import Execution
from app.lifecycle_store import record
from app.lifecycle_types import Fill
from app.local_backup import auto_after_snapshot, bundle, inspect_database, validated_bundle
from app.main import missing_sessions
from app.planning_db import Account, CashEntry
from app.reconciliation import reconcile
from app.validation_db import AccountMode
from scripts.local_ops import migrate, verify_opening
from tests.test_lifecycle import fill_payload

REPOSITORY=Path(__file__).resolve().parents[2]
STAMP=datetime(2026,1,8,2,tzinfo=UTC)


def launcher(tmp_path,monkeypatch):
    spec=spec_from_file_location("deploy",REPOSITORY/"scripts"/"deploy.py")
    module=module_from_spec(spec)
    spec.loader.exec_module(module)
    root=tmp_path/"Application Support"/"Tutle Trade"
    monkeypatch.setattr(module,"BASE",root)
    monkeypatch.setattr(module,"RUNTIME",root/"runtime")
    monkeypatch.setattr(module,"STATE",root/"runtime"/"server.json")
    monkeypatch.setattr(module,"DATABASE",root/"data"/"tutletrade.sqlite")
    module.management_dirs()
    return module


def test_migrations_initialize_once_then_preserve_existing_balance(tmp_path):
    path=tmp_path/"paper.sqlite"
    migrate(path,"simulation")
    migrate(path)
    engine=create_engine("sqlite:///"+str(path))
    with Session(engine) as db:
        assert db.get(AccountMode,1).mode=="PAPER"
        assert db.get(Account,1).cash=="60000"
        assert len(list(db.scalars(select(CashEntry))))==1
    assert reconcile(engine)["status"]=="PASS"


def test_live_requires_explicit_opening_and_never_injects_experimental_capital(tmp_path):
    path=tmp_path/"live.sqlite"
    migrate(path,"real")
    engine=create_engine("sqlite:///"+str(path))
    with store.write(engine,lambda:STAMP) as (db,_):
        assert db.get(Account,1).cash=="0" and not store.ledger(db).complete
        fact=Fill.model_validate(fill_payload("early-manual",when=STAMP-timedelta(minutes=1))|{"source":"manual"})
        result=record(db,fact,STAMP,{STAMP.date().isoformat()})
        assert result["status"]=="RECONCILIATION_REQUIRED"
    verify_opening(path,"51234.56","验收核对模拟券商凭证")
    with Session(engine) as db:
        assert db.get(Account,1).cash=="51234.56" and store.opening_verified(db)
        assert [row.kind for row in db.scalars(select(CashEntry))]==["VERIFIED_LIVE_OPENING"]
        assert len(list(db.scalars(select(Execution))))==1
    with pytest.raises(ValueError,match="已有账本"):
        verify_opening(path,"60000","不允许重复入金")


def test_restore_checks_checksum_mode_and_preserves_current_database(tmp_path,monkeypatch):
    app=launcher(tmp_path,monkeypatch)
    migrate(app.DATABASE,"simulation")
    backup=bundle(app.BASE)
    assert validated_bundle(backup)
    app.restore(backup)
    restored=app.BASE/"exports"/("restored-"+backup.name)/app.DATABASE.name
    assert inspect_database(restored)["mode"]=="PAPER"
    app.restore(backup,replace=True,confirmed=True)
    assert len(list((app.BASE/"backups"/"pre-restore").iterdir()))==1
    broken=backup/"files"/app.DATABASE.name
    with broken.open("ab") as writer:
        writer.write(b"corrupt checksum")
    with pytest.raises(ValueError,match="校验值"):
        app.restore(backup,replace=True,confirmed=True)
    assert inspect_database(app.DATABASE)["mode"]=="PAPER"


def test_snapshot_backup_periods_idempotent_and_pruned(tmp_path,monkeypatch):
    app=launcher(tmp_path,monkeypatch)
    migrate(app.DATABASE,"simulation")
    auto_after_snapshot(app.BASE,app.DATABASE,"2026-01-08")
    auto_after_snapshot(app.BASE,app.DATABASE,"2026-01-08")
    auto_after_snapshot(app.BASE,app.DATABASE,"2026-01-09")
    assert [len(list((app.BASE/"backups"/key).iterdir())) for key in ("daily","weekly","monthly")]==[2,1,1]
    from app import local_backup
    monkeypatch.setitem(local_backup.RETENTION,"daily",2)
    bundle(app.BASE,"daily",now=STAMP)
    bundle(app.BASE,"daily",now=STAMP+timedelta(days=1))
    assert len(list((app.BASE/"backups"/"daily").iterdir()))==2
    assert len(list((app.BASE/"backups"/"monthly").iterdir()))==1


def test_startup_catchup_only_returns_confirmed_missing_sessions():
    calendar={"2026-01-01","2026-01-02","2026-01-05","2026-01-06","2026-01-07"}
    assert missing_sessions(calendar,{"2026-01-05"},"2026-01-02","2026-01-06",4)==["2026-01-06"]
    assert missing_sessions(calendar,set(),None,"2026-01-06",4)==[]


def git(root,*args):
    return subprocess.run(["git",*args],cwd=root,text=True,capture_output=True,check=True).stdout.strip()


@pytest.mark.parametrize("fails",[False,True])
def test_git_update_and_rollback_without_user_changes(tmp_path,monkeypatch,fails):
    app=launcher(tmp_path,monkeypatch)
    source=tmp_path/"synthetic source"
    source.mkdir()
    git(source,"init","-b","main")
    git(source,"config","user.name","Fixture")
    git(source,"config","user.email","fixture@example.invalid")
    (source/"scripts").mkdir()
    for name in ("setup","start"):
        file=source/"scripts"/(name+".sh")
        file.write_text("#!/bin/sh\nexit 0\n")
        file.chmod(0o755)
    git(source,"add",".")
    git(source,"commit","-m","base")
    old=git(source,"rev-parse","HEAD")
    script=source/"scripts"/"setup.sh"
    script.write_text("#!/bin/sh\nexit 42\n" if fails else "#!/bin/sh\nprintf installed\\\\n\n")
    git(source,"add",".")
    git(source,"commit","-m","candidate")
    new=git(source,"rev-parse","HEAD")
    git(source,"tag","v1.0.1")
    destination=tmp_path/"installed worktree"
    git(tmp_path,"clone","--no-tags",str(source),str(destination))
    git(destination,"switch","-c","installed",old)
    git(destination,"remote","set-url","origin",app.ORIGIN)
    git(destination,"config","url."+source.as_uri()+".insteadOf",app.ORIGIN)
    git(destination,"config","protocol.file.allow","always")
    monkeypatch.setattr(app,"ROOT",destination)
    monkeypatch.setattr(app,"output",lambda *args,cwd=None:git(destination,*args))
    # Preserve the configured remote identity while real fetch uses Git's test-local URL rewrite.
    original=app.output
    monkeypatch.setattr(app,"output",lambda *args,cwd=None:app.ORIGIN if args==("git","remote","get-url","origin") else original(*args[1:]))
    migrate(app.DATABASE,"simulation")
    if fails:
        with pytest.raises(subprocess.CalledProcessError):
            app.update(confirmed=True)
        assert git(destination,"rev-parse","HEAD")==old
    else:
        app.update(confirmed=True)
        assert git(destination,"rev-parse","HEAD")==new
    assert reconcile(create_engine("sqlite:///"+str(app.DATABASE)))["status"]=="PASS"
    (destination/"untracked").write_text("private fixture")
    with pytest.raises(ValueError,match="工作区"):
        app.update(confirmed=True)
