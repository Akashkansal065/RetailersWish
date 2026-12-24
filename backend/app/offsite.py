"""Send a file to storage on another server: Amazon S3, or any service that works like it.

The address, bucket and key come from BACKUP_S3_ENDPOINT, BACKUP_S3_REGION, BACKUP_S3_BUCKET,
BACKUP_S3_KEY_ID and BACKUP_S3_SECRET. Requests are signed with AWS Signature Version 4.
"""

import hashlib
import hmac
import os
from datetime import UTC, datetime
from http.client import HTTPConnection, HTTPSConnection
from pathlib import Path
from typing import NamedTuple
from urllib.parse import quote, urlsplit

NAMES = ("ENDPOINT", "REGION", "BUCKET", "KEY_ID", "SECRET")
MOST = 5 * 1024**3  # bytes. What S3 takes in one request.


class Storage(NamedTuple):
    endpoint: str
    region: str
    bucket: str
    key_id: str
    secret: str


def storage() -> Storage | None:
    """The settings, or None when nobody asked for copies elsewhere."""
    found = {name: os.environ.get(f"BACKUP_S3_{name}", "").strip() for name in NAMES}
    if not any(found.values()):
        return None
    if missing := [f"BACKUP_S3_{name}" for name, value in found.items() if not value]:
        raise RuntimeError(f"Backups are not copied elsewhere, because these are empty: {', '.join(missing)}")
    return Storage(*found.values())


def authorization(
    to: Storage, method: str, path: str, headers: dict[str, str], now: datetime
) -> str:
    """The Authorization header. The other headers must be in lower case, with the host and
    x-amz-content-sha256 among them."""
    names = ";".join(sorted(headers))
    asked = "\n".join([
        method, path, "", *(f"{name}:{headers[name]}" for name in sorted(headers)), "",
        names, headers["x-amz-content-sha256"],
    ])
    scope = f"{now:%Y%m%d}/{to.region}/s3/aws4_request"
    text = "\n".join([
        "AWS4-HMAC-SHA256", f"{now:%Y%m%dT%H%M%SZ}", scope, hashlib.sha256(asked.encode()).hexdigest(),
    ])
    key = f"AWS4{to.secret}".encode()
    for part in (*scope.split("/"), text):
        key = hmac.digest(key, part.encode(), "sha256")
    return (
        f"AWS4-HMAC-SHA256 Credential={to.key_id}/{scope},SignedHeaders={names},Signature={key.hex()}"
    )


def send(file: Path, to: Storage) -> None:
    """Returns only when the storage has the whole file: it compares the checksum itself."""
    size = file.stat().st_size
    if size > MOST:
        raise RuntimeError(f"{file.name} is over 5 GB, which is too large to copy in one piece")
    address = urlsplit(to.endpoint)
    path = quote(f"{address.path.rstrip('/')}/{to.bucket}/{file.name}")
    now = datetime.now(UTC)
    with file.open("rb") as data:
        checksum = hashlib.file_digest(data, "sha256").hexdigest()
        data.seek(0)
        headers = {
            "host": address.netloc, "x-amz-content-sha256": checksum,
            "x-amz-date": f"{now:%Y%m%dT%H%M%SZ}",
        }
        headers["authorization"] = authorization(to, "PUT", path, headers, now)
        headers["content-length"] = str(size)
        kind = HTTPConnection if address.scheme == "http" else HTTPSConnection
        connection = kind(address.netloc, timeout=120)
        try:
            connection.request("PUT", path, body=data, headers=headers)
            reply = connection.getresponse()
            said = reply.read(500).decode(errors="replace")
        finally:
            connection.close()
    if reply.status != 200:
        raise RuntimeError(f"The storage did not take {file.name} (error {reply.status}): {said}")
