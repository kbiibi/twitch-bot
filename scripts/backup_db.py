"""Consistent SQLite backup, including committed WAL data, without bot tokens."""
import argparse
from contextlib import closing
from pathlib import Path
import sqlite3


def backup(source, output):
    source, output = Path(source).resolve(), Path(output).resolve()
    if not source.is_file():
        raise ValueError("Исходная база не найдена")
    output.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation prevents replacing an existing backup or the live DB.
    with output.open("xb"):
        output.chmod(0o600)
    try:
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as origin:
            with closing(sqlite3.connect(output)) as target:
                origin.backup(target)
    except BaseException:
        output.unlink(missing_ok=True)
        raise
    return output


def main():
    parser = argparse.ArgumentParser(description="Сохранить SQLite для переноса бота")
    parser.add_argument("--source", default="data/bot.sqlite3")
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    try:
        result = backup(args.source, args.output)
    except (ValueError, FileExistsError, sqlite3.Error, OSError) as exc:
        parser.exit(1, f"Резервная копия не создана ({type(exc).__name__}). Проверьте пути и права; существующие файлы не перезаписываются.\n")
    print(f"Резервная копия сохранена: {result}")


if __name__ == "__main__":
    main()
