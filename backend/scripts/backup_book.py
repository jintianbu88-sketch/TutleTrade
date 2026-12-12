"""Create or restore a verified standalone SQLite copy without overwriting files."""
import argparse
import os
from pathlib import Path
import sqlite3
from tempfile import NamedTemporaryFile


def copy_book(source: Path, target: Path):
    if target.exists():
        raise FileExistsError(target)
    source = source.resolve(strict=True)
    with NamedTemporaryFile(prefix=".tutle-book-", dir=target.parent) as temp:
        with sqlite3.connect(source.as_uri() + "?mode=ro", uri=True) as original, sqlite3.connect(temp.name) as copied:
            original.backup(copied)
            if copied.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise RuntimeError("SQLite integrity verification failed")
            if copied.execute("PRAGMA foreign_key_check").fetchall():
                raise RuntimeError("SQLite foreign key verification failed")
            if not copied.execute("SELECT 1 FROM alembic_version").fetchone():
                raise RuntimeError("Missing Alembic revision")
        os.link(temp.name, target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Database or backup to copy")
    parser.add_argument("target", type=Path, help="New destination path")
    args = parser.parse_args()
    copy_book(args.source, args.target)


if __name__ == "__main__":
    main()
