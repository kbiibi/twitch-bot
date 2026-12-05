import sqlite3
import pytest
from scripts.backup_db import backup


def test_backup_copies_committed_wal_and_preserves_source(tmp_path):
    source, output = tmp_path / "source.sqlite3", tmp_path / "backup.sqlite3"
    with sqlite3.connect(source) as connection:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("CREATE TABLE data(value TEXT)")
        connection.execute("INSERT INTO data VALUES('saved')")
        connection.commit()
        assert backup(source, output) == output
        assert connection.execute("SELECT value FROM data").fetchone()[0] == "saved"
    with sqlite3.connect(output) as copied:
        assert copied.execute("SELECT value FROM data").fetchone()[0] == "saved"
    with pytest.raises(FileExistsError):
        backup(source, output)
    with pytest.raises(FileExistsError):
        backup(source, source)


def test_missing_source_does_not_create_empty_database(tmp_path):
    source, output = tmp_path / "missing.sqlite3", tmp_path / "backup.sqlite3"
    with pytest.raises(ValueError):
        backup(source, output)
    assert not source.exists() and not output.exists()
