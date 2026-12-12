"""Loopback-only production entry point. A random marker identifies the process."""
import os
from pathlib import Path
import sys

import uvicorn


def main():
    if len(sys.argv)!=3:
        raise SystemExit("Usage: python -m app.local_server PROCESS_MARKER PORT")
    marker, port=sys.argv[1:]
    root=Path(__file__).resolve().parents[2]
    os.environ["TUTLE_STATIC_DIR"]=str(root/"frontend"/"dist")
    os.environ["TUTLE_INSTANCE_MARKER"]=marker
    uvicorn.run("app.main:app",host="127.0.0.1",port=int(port),proxy_headers=False,timeout_graceful_shutdown=45)


if __name__=="__main__":
    main()
