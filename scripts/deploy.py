"""Standard-library launcher for macOS or Linux CI. No system dependencies are installed."""
from contextlib import contextmanager
from datetime import UTC, datetime
import fcntl
import json
import os
from pathlib import Path
import platform
import re
import secrets
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from urllib.error import URLError
from urllib.request import build_opener, ProxyHandler

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT/"backend"
FRONTEND = ROOT/"frontend"
VENV = BACKEND/".venv"/"bin"/"python"
BASE = Path(os.environ.get("TUTLETRADE_HOME", str(Path.home()/"Library"/"Application Support"/"TutleTrade"))).expanduser().resolve()
RUNTIME = BASE/"runtime"
DATABASE = BASE/"data"/"tutletrade.sqlite"
STATE = RUNTIME/"server.json"
APP_NAME = "app.local_server"
BRANCH = "release/v1.0.0-rc.1"
ORIGIN = "https://github.com/jintianbu88-sketch/TutleTrade.git"
PYTHON = os.environ.get("TUTLETRADE_PYTHON", sys.executable)
HEAD = "0005"
OPENER = build_opener(ProxyHandler())


def load_backup():
    # Import a standard-library-only module without depending on the project's venv.
    sys.path.insert(0,str(BACKEND))
    from app import local_backup
    return local_backup


def run(args, *, cwd=None, env=None, quiet=False):
    return subprocess.run([str(x) for x in args],cwd=cwd or ROOT,env=env,check=True,text=True,capture_output=quiet)


def output(*args, cwd=None):
    return run(args,cwd=cwd,quiet=True).stdout.strip()


def version_of(*args):
    try:
        return output(*args)
    except (OSError,subprocess.CalledProcessError):
        return None


def management_dirs():
    BASE.mkdir(parents=True,exist_ok=True,mode=0o700)
    for name in ("data","config","backups","logs","exports","runtime"):
        (BASE/name).mkdir(exist_ok=True,mode=0o700)


@contextmanager
def lock():
    management_dirs()
    path=RUNTIME/"operation.lock"
    with path.open("a") as handle:
        try:
            fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("另一个 TutleTrade 运维操作正在执行") from exc
        yield


def read_state():
    try:
        state=json.loads(STATE.read_text())
        if type(state["pid"]) is not int or state["pid"]<=1 or not re.fullmatch(r"[0-9a-f]{32}",state["marker"]):
            raise ValueError("运行状态文件无效")
        return state
    except FileNotFoundError:
        return None


def owns(state):
    try:
        command=output("ps","-ww","-p",str(state["pid"]),"-o","command=")
    except subprocess.CalledProcessError:
        return False
    return bool(re.search(r"(?:^|\s)-m app\.local_server "+state["marker"]+r" "+str(state["port"])+r"(?:\s|$)",command))


def stopped():
    state=read_state()
    if state and owns(state):
        raise ValueError("请先停止当前 TutleTrade 服务")
    if state:
        STATE.unlink(missing_ok=True)


def port_number():
    path=BASE/"config"/"runtime.json"
    persisted=json.loads(path.read_text()).get("port",8000) if path.is_file() else 8000
    port=int(os.environ.get("TUTLETRADE_PORT",persisted))
    if not 1024<=port<=65535:
        raise ValueError("端口须为 1024–65535")
    return port


def port_free(port):
    with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        try:
            sock.bind(("127.0.0.1",port))
            return True
        except OSError:
            return False


def configure():
    env_file=BASE/"config"/".env"
    if not env_file.exists():
        try:
            with env_file.open("x") as handle:
                handle.write("MARKET_PROVIDER=akshare_tencent\nDAILY_SYNC_ENABLED=true\nCATCHUP_DAYS=14\n")
        except FileExistsError:
            pass
        env_file.chmod(0o600)
    config=BASE/"config"/"runtime.json"
    if not config.exists():
        try:
            with config.open("x") as handle:
                json.dump({"port":8000},handle)
        except FileExistsError:
            pass


def runtime_environment(path=DATABASE):
    return {**os.environ,"TUTLE_MANAGED_ROOT":str(BASE),"TUTLE_ENV_FILE":str(BASE/"config"/".env"),
            "DATABASE_URL":"sqlite:///"+str(path),"TUTLE_GIT_COMMIT":version_of("git","rev-parse","HEAD") or "",
            "TUTLE_NODE_VERSION":version_of("node","--version") or "","TUTLE_LISTEN":f"127.0.0.1:{port_number()}"}


def install_tools():
    versions={"python":version_of(PYTHON,"--version"),"node":version_of("node","--version"),
              "npm":version_of("npm","--version"),"git":version_of("git","--version"),
              "brew":shutil.which("brew")}
    py=versions["python"] or ""
    if not py.startswith("Python 3.12."):
        raise ValueError("需 Python 3.12；macOS 可自行运行 brew install python@3.12，然后设置 TUTLETRADE_PYTHON=python3.12")
    node=versions["node"] or ""
    if not node.startswith("v24."):
        raise ValueError("需 Node.js 24 LTS；可安装 Node.js 24 官方包或运行 brew install node@24")
    for name in ("npm","git"):
        if not versions[name]:
            raise ValueError(f"缺少 {name}；npm 随 Node.js 提供，Git 可用 xcode-select --install 安装")
    if platform.system()=="Darwin":
        release=platform.mac_ver()[0]
        if int(release.split(".")[0])<14:
            raise ValueError("锁定依赖安装支持 macOS 14 或以上")
        if platform.machine() not in {"arm64","x86_64"}:
            raise ValueError("仅支持 Apple Silicon 与 Intel Mac")
    elif platform.system()!="Linux":
        raise ValueError("此安装器支持 macOS 与 Linux CI")
    for path in (ROOT, BACKEND, FRONTEND,BASE):
        if not os.access(path,os.R_OK|os.W_OK|os.X_OK):
            raise ValueError(f"目录权限不足：{path}")
        if shutil.disk_usage(path).free<1024**3:
            raise ValueError(f"请为目录所在磁盘预留至少 1 GiB：{path}")
    print(json.dumps({"system":platform.system(),"macos":platform.mac_ver()[0],"architecture":platform.machine(),
                      "tools":versions,"port_available":port_free(port_number())},ensure_ascii=False),flush=True)


def setup(*, backup_first=True):
    stopped()
    install_tools()
    configure()
    # Detect legacy development data, leave it untouched, and direct the owner to the opt-in import.
    legacy=BACKEND/"tutletrade.sqlite"
    if legacy.exists() and not DATABASE.exists():
        print("检测到开发目录中的旧数据库。旧库已保留；正式目录迁移请按升级指南操作。",flush=True)
    backup=load_backup()
    existing=[p for p in backup.sources(BASE) if not p.name.endswith(".replays.sqlite")]
    if backup_first and any(backup.inspect_database(path)["revision"]!=HEAD for path in existing):
        print(f"迁移前备份 {backup.bundle(BASE,'pre-migration')}",flush=True)
    if not VENV.is_file():
        run([PYTHON,"-m","venv",BACKEND/".venv"])
    if not output(VENV,"--version").startswith("Python 3.12."):
        raise ValueError("现有 .venv 不是 Python 3.12，请保留旧环境并用新的代码目录运行")
    run([VENV,"-m","pip","install","--disable-pip-version-check","-r",BACKEND/"requirements.txt"])
    run([VENV,"-m","pip","check"])
    run(["npm","ci","--no-audit","--no-fund"],cwd=FRONTEND)
    run(["npm","run","build"],cwd=FRONTEND)
    if not (FRONTEND/"dist"/"index.html").is_file():
        raise ValueError("前端产物缺失")
    kind=os.environ.get("TUTLETRADE_ACCOUNT_KIND")
    if kind not in {None,"real","simulation"}:
        raise ValueError("初始化类型须为 simulation 或显式 real")
    for path in [DATABASE,*[p for p in existing if p!=DATABASE]]:
        if path.is_file() and path==DATABASE and kind:
            mode=backup.inspect_database(path).get("mode")
            if mode and mode!={"real":"LIVE","simulation":"PAPER"}[kind]:
                raise ValueError("已有数据目录类别不匹配，请选择独立目录")
        args=[VENV,"-m","scripts.local_ops","migrate",path]
        if path==DATABASE and (not path.exists() or kind):
            args.extend(["--kind",kind or "simulation"])
        run(args,cwd=BACKEND,env=runtime_environment(path))
        if backup.inspect_database(path)["revision"]!=HEAD:
            raise ValueError("迁移后校验未通过")
    smoke()
    print(f"安装完成。运行 ./scripts/start.sh；数据目录 {BASE}",flush=True)


def smoke():
    code="from fastapi.testclient import TestClient; from app.main import app; c=TestClient(app); assert c.get('/api/health').status_code==200; r=c.post('/api/risk/size',json={'equity':'60000','cash':'60000','entry':'20','n':'0.6'}); assert r.status_code==200 and r.json()['shares']==200"
    env={**runtime_environment(),"DAILY_SYNC_ENABLED":"false"}
    env.pop("TUTLE_STATIC_DIR",None)
    run([VENV,"-c",code],cwd=BACKEND,env=env)


def health_response(port):
    with OPENER.open(f"http://127.0.0.1:{port}/api/local/health",timeout=1) as response:
        return json.load(response)


def start(*, open_browser=True):
    configure()
    stopped()
    if not VENV.is_file() or not (FRONTEND/"dist"/"index.html").is_file() or not DATABASE.is_file():
        raise ValueError("尚未安装，请先运行 setup.sh")
    tools=load_backup()
    for path in tools.sources(BASE):
        replay=path.name.endswith(".replays.sqlite")
        if tools.inspect_database(path,replay=replay)["revision"]!=("replay/1" if replay else HEAD):
            raise ValueError("数据库版本不兼容，请先执行一次安全安装或升级")
    port=port_number()
    if not port_free(port):
        raise ValueError(f"127.0.0.1:{port} 已被占用")
    marker=secrets.token_hex(16)
    logfile=BASE/"logs"/"server.log"
    with logfile.open("a") as log:
        process=subprocess.Popen([str(VENV),"-m",APP_NAME,marker,str(port)],cwd=BACKEND,env=runtime_environment(),
                                 stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True)
    identity={"pid":process.pid,"marker":marker,"port":port}
    success=False
    try:
        for _ in range(120):
            if process.poll() is not None:
                break
            try:
                response=health_response(port)
                if response.get("instance")==marker and response.get("status")=="ok":
                    success=True
                    break
            except (OSError,URLError,ValueError):
                pass
            time.sleep(.25)
    finally:
        if not success and process.poll() is None:
            process.terminate()
            process.wait(timeout=45)
    if not success:
        raise ValueError(f"启动未通过健康检查，日志：{logfile}")
    try:
        with STATE.open("x") as handle:
            json.dump(identity,handle)
    except Exception:
        process.terminate()
        process.wait(timeout=45)
        raise
    url=f"http://127.0.0.1:{port}"
    print(f"TutleTrade 运行于 {url}；日志：{logfile}",flush=True)
    if open_browser and platform.system()=="Darwin" and os.environ.get("TUTLETRADE_NO_BROWSER")!="1":
        subprocess.run(["open",url],check=False)


def stop():
    state=read_state()
    if state is None:
        print("没有正在运行的 TutleTrade 服务")
        return
    if not owns(state):
        STATE.unlink(missing_ok=True)
        print("旧标识已清理，没有向其他进程发送信号")
        return
    os.kill(state["pid"],signal.SIGTERM)
    for _ in range(220):
        if not owns(state):
            STATE.unlink(missing_ok=True)
            print("TutleTrade 已停止")
            return
        time.sleep(.25)
    raise ValueError("优雅停止超时；保留运行标识和日志，请检查写入或网络任务")


def checkpoint(path):
    if not path.exists():
        return
    with sqlite3.connect(path,timeout=0) as db:
        if db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]:
            raise ValueError("已有 SQLite 正在使用，无法切换文件")
        db.execute("BEGIN EXCLUSIVE")
        db.rollback()


def restore(folder, *, replace=False, confirmed=False, backup_first=True):
    stopped()
    tools=load_backup()
    contents=tools.validated_bundle(folder.resolve(strict=True))
    if not replace:
        destination=BASE/"exports"/("restored-"+folder.name)
        if destination.exists():
            raise FileExistsError("恢复目录已存在")
        with TemporaryDirectory(prefix=".restore-",dir=BASE/"exports") as tmp:
            work=Path(tmp)/"data"
            work.mkdir()
            for rel, source in contents.items():
                target=work/rel
                target.parent.mkdir(parents=True,exist_ok=True)
                tools.sqlite_copy(source,target)
            work.rename(destination)
        print(f"已恢复到独立目录 {destination}",flush=True)
        return
    if not confirmed:
        if not sys.stdin.isatty() or input("覆盖现有目标数据库？输入 RESTORE 确认：")!="RESTORE":
            raise ValueError("覆盖未获明确确认")
    for relative, source in contents.items():
        target=BASE/"data"/relative
        if target.is_symlink() or target.parent.resolve()!=target.parent.absolute():
            raise ValueError("目标数据路径包含符号链接")
        checkpoint(target)
        if target.exists() and tools.inspect_database(source,replay=source.name.endswith(".replays.sqlite")).get("mode") != tools.inspect_database(target,replay=target.name.endswith(".replays.sqlite")).get("mode") and backup_first:
            raise ValueError("备份账户模式和现有文件不一致")
    if backup_first:
        print(f"恢复前备份 {tools.bundle(BASE,'pre-restore')}",flush=True)
    # Prepare the full replacement set before moving any live file. Preserve originals on failure.
    with TemporaryDirectory(prefix=".restore-",dir=BASE/"data") as temp:
        staging=Path(temp)
        for relative,source in contents.items():
            staged=staging/"new"/relative
            staged.parent.mkdir(parents=True,exist_ok=True)
            tools.sqlite_copy(source,staged)
        installed=[]
        preserved=[]
        try:
            for relative in contents:
                destination=BASE/"data"/relative
                destination.parent.mkdir(parents=True,exist_ok=True)
                if destination.exists():
                    storage=staging/"old"/relative
                    storage.parent.mkdir(parents=True,exist_ok=True)
                    destination.rename(storage)
                    preserved.append((storage,destination))
                (staging/"new"/relative).rename(destination)
                installed.append(destination)
        except OSError:
            for path in reversed(installed):
                path.unlink()
            for path,destination in reversed(preserved):
                path.rename(destination)
            raise
    print("已恢复并核验；请在启动前按需要运行对应版本的迁移。",flush=True)


def doctor(as_json=False):
    state=read_state()
    occupied=not port_free(port_number())
    values={"application":load_backup().APPLICATION_VERSION,"commit":version_of("git","rev-parse","HEAD"),
            "system":platform.system(),"macos":platform.mac_ver()[0],"architecture":platform.machine(),
            "python":version_of(PYTHON,"--version"),"node":version_of("node","--version"),
            "npm":version_of("npm","--version"),"git":version_of("git","--version"),"homebrew":bool(shutil.which("brew")),
            "data_root":str(BASE),"free_bytes":shutil.disk_usage(BASE).free,
            "configured_port":port_number(),"port_in_use":occupied,"running":bool(state and owns(state))}
    if DATABASE.exists():
        try:
            values["database"]=load_backup().inspect_database(DATABASE)
        except ValueError as exc:
            values["database_error"]=str(exc)
    if values["running"]:
        try:
            with OPENER.open(f"http://127.0.0.1:{state['port']}/api/diagnostics",timeout=3) as response:
                values["diagnostics"]=json.load(response)
        except (OSError,ValueError) as exc:
            values["diagnostics_error"]=type(exc).__name__
    else:
        values["known_issue"]="服务未运行；行情、同步及对账状态需启动后查看"
    content=json.dumps(values,ensure_ascii=False,indent=2)
    print(content)
    if as_json:
        (BASE/"exports"/f"diagnostics-{datetime.now(UTC).strftime('%Y%m%dT%H%M%S')}-{secrets.token_hex(3)}.json").write_text(content+"\n")


def approved_target(requested):
    raw=output("git","remote","get-url","origin")
    if raw not in {ORIGIN,ORIGIN.removesuffix(".git"),"git@github.com:jintianbu88-sketch/TutleTrade.git"}:
        raise ValueError("origin 与 TutleTrade 官方仓库不一致")
    if output("git","status","--porcelain","--untracked-files=all"):
        raise ValueError("工作区有修改或未跟踪文件，停止升级")
    if requested:
        if requested==BRANCH:
            return "refs/heads/"+requested
        if re.fullmatch(r"v?1\.\d+\.\d+(?:-rc\.\d+)?",requested):
            return "refs/tags/"+requested
        raise ValueError("仅允许显式候选分支或符合 V1 格式的标签")
    tags=output("git","ls-remote","--tags","--refs","origin")
    stable=[]
    for line in tags.splitlines():
        reference=line.split()[-1]
        match=re.fullmatch(r"refs/tags/v?(1)\.(\d+)\.(\d+)",reference)
        if match:
            stable.append((tuple(map(int,match.groups())),reference))
    if not stable:
        raise ValueError(f"没有已批准的 V1 稳定标签；候选升级须明确指定 --target {BRANCH}")
    return max(stable)[1]


def update(target=None, *, confirmed=False):
    if not (ROOT/".git").exists():
        raise ValueError("ZIP 安装请看 docs/UPGRADE_GUIDE.md")
    reference=approved_target(target)
    previous=output("git","rev-parse","HEAD")
    prior_branch=version_of("git","symbolic-ref","--quiet","--short","HEAD")
    run(["git","fetch","--no-tags","origin",reference])
    approved=output("git","rev-parse","FETCH_HEAD^{commit}")
    run(["git","merge-base","--is-ancestor",previous,approved])
    print(f"升级目标 {reference} {approved}\n"+output("git","log","--oneline",f"{previous}..{approved}"),flush=True)
    if not confirmed and (not sys.stdin.isatty() or input("输入 UPDATE 确认升级：")!="UPDATE"):
        raise ValueError("升级未获确认")
    stop()
    backup=load_backup()
    captured=backup.bundle(BASE,"pre-update")
    print(f"升级前备份：{captured}",flush=True)
    try:
        run(["git","switch","--detach",approved])
        # Execute the target's installer with its dependency and schema definitions.
        run([ROOT/"scripts"/"setup.sh","--upgrade-internal"],env={**os.environ,"TUTLETRADE_LOCK_HELD":"1"})
        run([ROOT/"scripts"/"start.sh","--upgrade-internal"],
            env={**os.environ,"TUTLETRADE_LOCK_HELD":"1","TUTLETRADE_NO_BROWSER":"1"})
    except (OSError,ValueError,subprocess.CalledProcessError):
        print("升级失败，尝试恢复原代码和升级前数据库",file=sys.stderr,flush=True)
        stop()
        run(["git","switch",prior_branch] if prior_branch else ["git","switch","--detach",previous])
        if captured:
            restore(captured,replace=True,confirmed=True,backup_first=False)
        print(f"已切回 {previous}；运行 ./scripts/setup.sh 恢复旧依赖及构建，然后 ./scripts/start.sh。升级前备份：{captured}",file=sys.stderr)
        raise


def main():
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    tasks=parser.add_subparsers(dest="task",required=True)
    setup_args=tasks.add_parser("setup")
    setup_args.add_argument("--upgrade-internal",action="store_true",help=argparse.SUPPRESS)
    for task in ("start","stop","backup"):
        sub=tasks.add_parser(task)
        if task=="start":
            sub.add_argument("--upgrade-internal",action="store_true",help=argparse.SUPPRESS)
    doctor_args=tasks.add_parser("doctor")
    doctor_args.add_argument("--json",action="store_true")
    restore_args=tasks.add_parser("restore")
    restore_args.add_argument("folder",type=Path)
    restore_args.add_argument("--replace",action="store_true")
    restore_args.add_argument("--yes-replace",action="store_true")
    update_args=tasks.add_parser("update")
    update_args.add_argument("--target")
    update_args.add_argument("--yes",action="store_true")
    args=parser.parse_args()
    os.umask(0o077)
    if args.task in {"setup","start"} and args.upgrade_internal and os.environ.get("TUTLETRADE_LOCK_HELD")=="1":
        if args.task=="setup":
            setup(backup_first=False)
        else:
            start(open_browser=False)
        return
    with lock():
        match args.task:
            case "setup": setup()
            case "start": start()
            case "stop": stop()
            case "doctor": doctor(args.json)
            case "backup":
                saved=load_backup().bundle(BASE)
                if saved is None:
                    raise ValueError("没有可备份的 SQLite 数据")
                print(saved)
            case "restore": restore(args.folder,replace=args.replace,confirmed=args.yes_replace)
            case "update": update(args.target,confirmed=args.yes)


if __name__=="__main__":
    try:
        main()
    except (OSError,ValueError,RuntimeError,sqlite3.Error,subprocess.SubprocessError) as exc:
        print(f"TutleTrade：{exc}",file=sys.stderr)
        raise SystemExit(1) from None
