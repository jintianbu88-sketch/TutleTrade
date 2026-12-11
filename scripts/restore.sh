#!/bin/sh
set -eu
here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)
python=${TUTLETRADE_PYTHON:-python3.12}
if ! command -v "$python" >/dev/null 2>&1; then
  python=${TUTLETRADE_PYTHON:-python3}
fi
if ! command -v "$python" >/dev/null 2>&1; then
  printf '%s\n' '缺少 Python 3.12。请先安装，并将 TUTLETRADE_PYTHON 指向对应命令。' >&2
  exit 1
fi
if ! "$python" -c 'import sys; raise SystemExit(sys.version_info < (3,11))'; then
  printf '%s\n' '请选择 Python 3.12，旧版系统 Python 无法运行本安装器。' >&2
  exit 1
fi
exec "$python" "$here/deploy.py" "restore" "$@"
