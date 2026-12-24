"""Keeps a list of what went wrong by itself, for the people who run the service."""

import hashlib
import secrets
import sys
import traceback

from fastapi import Request
from fastapi.responses import JSONResponse

from app.db import transaction


def visitor(request: Request) -> tuple[str, str]:
    """Where a request comes from: the address and the browser's own description."""
    return (
        request.client.host if request.client else "",
        request.headers.get("user-agent", "")[:300],
    )


def report(pool, source: str, kind: str, place: str, message: str, details: str, who=None) -> str:
    """Returns the reference that the person sees, so that support can find this one."""
    reference = secrets.token_hex(3).upper()
    business, user = who or (None, None)
    with transaction(pool) as db:
        db.execute(
            "SELECT report_error(%s, %s, %s, %s, %s, %s, %s, %s)",
            (business, user, source, hashlib.sha256(kind.encode()).hexdigest()[:16], reference,
             *(text.replace("\0", "") for text in (place, message, details))),
        )
    return reference


def catcher(source: str):
    """Handles every error that nobody expected. The server still prints it as well."""
    def handle(request: Request, error: Exception) -> JSONResponse:
        text = "Something went wrong on our side"
        frames = traceback.extract_tb(error.__traceback__)
        ours = next((f for f in reversed(frames) if "/app/" in f.filename), frames[-1] if frames else None)
        where = f"{ours.filename.rsplit('/app/', 1)[-1]}:{ours.name}" if ours else ""
        # The database's own messages can repeat a customer's details after the first line.
        message = str(error).split("\n", 1)[0]
        try:
            reference = report(
                request.app.state.pool, source, f"{source} {type(error).__name__} {where}",
                f"{request.method} {request.url.path}", f"{type(error).__name__}: {message}",
                "".join(traceback.format_list(frames[-15:])), getattr(request.state, "who", None),
            )
            text += f". We can see what happened. If you write to us, mention {reference}."
        except Exception as second:  # noqa: BLE001 - for example when the database is down
            print(f"Could not record an error: {second}", file=sys.stderr)
        return JSONResponse({"detail": text}, 500)
    return handle
