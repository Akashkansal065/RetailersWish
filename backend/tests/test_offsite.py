"""Copies of the backups on another server."""

import hashlib
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from typing import ClassVar

import pytest

from app import backup, offsite

NOW = datetime.now(UTC)


@pytest.fixture
def bucket(monkeypatch):
    """A small stand-in for the storage. It refuses everything while it is "broken"."""

    class Storage(BaseHTTPRequestHandler):
        files: ClassVar[dict[str, bytes]] = {}
        broken = False

        def do_PUT(self):
            data = self.rfile.read(int(self.headers["Content-Length"]))
            good = hashlib.sha256(data).hexdigest() == self.headers["x-amz-content-sha256"]
            good = good and "Credential=key/" in self.headers["Authorization"] and not Storage.broken
            if good:
                Storage.files[self.path] = data
            self.send_response(200 if good else 403)
            self.end_headers()
            self.wfile.write(b"" if good else b"AccessDenied")

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Storage)
    Thread(target=server.serve_forever, daemon=True).start()
    for name, value in zip(offsite.NAMES, (f"http://127.0.0.1:{server.server_port}", "ap-south-1", "copies", "key", "secret"), strict=True):
        monkeypatch.setenv(f"BACKUP_S3_{name}", value)
    yield Storage
    server.shutdown()
    server.server_close()


def dump(folder, age=timedelta()):
    file = folder / f"{NOW - age:%Y%m%d-%H%M%S}.dump"
    file.write_bytes(b"rows" * 100_000)
    file.with_suffix(".json").write_text("{}")
    return file


def test_the_signature_is_the_one_amazon_shows():
    # The first example of "Authenticating Requests: Using the Authorization Header" for S3.
    empty = hashlib.sha256(b"").hexdigest()
    to = offsite.Storage("", "us-east-1", "examplebucket", "AKIAIOSFODNN7EXAMPLE", "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY")
    made = offsite.authorization(to, "GET", "/test.txt", {
        "host": "examplebucket.s3.amazonaws.com", "range": "bytes=0-9",
        "x-amz-content-sha256": empty, "x-amz-date": "20130524T000000Z",
    }, datetime(2013, 5, 24, tzinfo=UTC))
    assert made.endswith("Signature=f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41")


def test_every_backup_is_copied_once(bucket, tmp_path):
    old, new = dump(tmp_path, timedelta(days=1)), dump(tmp_path)
    assert backup.copy(tmp_path) == 2
    assert bucket.files[f"/copies/{new.name}"] == new.read_bytes()
    assert set(bucket.files) == {f"/copies/{one.stem}.{kind}" for one in (old, new) for kind in ("dump", "json")}
    assert backup.copy(tmp_path) == 0


def test_a_failed_copy_is_told_and_tried_again(bucket, tmp_path):
    dump(tmp_path)
    bucket.broken = True
    with pytest.raises(RuntimeError, match="403.*AccessDenied"):
        backup.copy(tmp_path)
    assert not backup.healthy(tmp_path, NOW)
    bucket.broken = False
    assert backup.copy(tmp_path) == 1
    assert backup.healthy(tmp_path, NOW) and not backup.healthy(tmp_path, NOW + timedelta(hours=27))


def test_without_storage_nothing_is_copied(monkeypatch, tmp_path):
    for name in offsite.NAMES:
        monkeypatch.delenv(f"BACKUP_S3_{name}", raising=False)
    dump(tmp_path)
    assert backup.copy(tmp_path) == 0 and backup.healthy(tmp_path, NOW)
    monkeypatch.setenv("BACKUP_S3_BUCKET", "copies")
    with pytest.raises(RuntimeError, match="BACKUP_S3_ENDPOINT, BACKUP_S3_REGION"):
        backup.copy(tmp_path)


def test_old_marks_go_with_their_backup(tmp_path):
    old = dump(tmp_path, timedelta(days=40))
    old.with_suffix(".copied").touch()
    dump(tmp_path)
    backup.remove_old(tmp_path, NOW)
    assert not list(tmp_path.glob(f"{old.stem}*"))
