"""The panel for the people who run the service. It is a web server of its own, with its own
address, database login and sign-in, so nothing in a shop can lead into it."""

import base64
import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import Cookie, FastAPI, HTTPException, Request, Response
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app import vault
from app.db import open_pool, transaction
from app.faults import catcher, visitor
from app.fields import Password, Username
from app.panel import billing, breaches, products, service, shops, support, team
from app.panel.core import SignedIn
from app.security import hash_password, matching_step, new_token, password_matches, token_hash

SESSION_HOURS = 12
MAX_FAILURES = 10
CODE = "panel "  # Stands in login_failures where a shop code would. No shop code has a space.


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.pool = open_pool("PANEL_DATABASE_URL", "retailerswish_panel")
    yield
    app.state.pool.close()


app = FastAPI(title="RetailersWish panel", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(GZipMiddleware, minimum_size=1000)
ROUTERS = [one.router for one in (shops, billing, support, service, team, breaches, products)]
for router in ROUTERS:
    app.include_router(router)
app.add_exception_handler(Exception, catcher("panel"))


@app.exception_handler(vault.NoSecretsKey)
def no_secrets_key(request: Request, error: vault.NoSecretsKey) -> Response:
    return JSONResponse({"detail": str(error)}, 500)


@app.middleware("http")
async def protect(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Robots-Tag"] = "noindex"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    )
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


class Login(BaseModel):
    username: Username
    password: str
    code: str = ""


@app.post("/api/login", status_code=204)
def login(body: Login, request: Request, response: Response):
    pool, who = request.app.state.pool, (CODE, body.username)
    with transaction(pool) as db:
        db.execute("DELETE FROM login_failures WHERE at < now() - interval '15 minutes'")
        failures = db.execute(
            "SELECT count(*) AS n FROM login_failures WHERE code = %s AND username = %s", who).fetchone()["n"]
        user = db.execute(
            "SELECT id, password_hash, totp, totp_step FROM panel_users WHERE username = %s AND active",
            (body.username,)).fetchone()
    if failures >= MAX_FAILURES:
        raise HTTPException(429, "Too many wrong passwords. Try again in 15 minutes.")
    problem, step = None, 0
    if not password_matches(user and user["password_hash"], body.password):
        problem = "The username or password is wrong"
    elif user["totp"]:
        if not body.code:
            raise HTTPException(428, "Enter the code from your authenticator app")
        step = matching_step(vault.decrypt(f"totp:{user['id']}", user["totp"]), body.code, user["totp_step"])
        if step is None:
            problem = "This code is wrong or was used before. Wait for the next one."
    if problem:
        with transaction(pool) as db:
            db.execute("INSERT INTO login_failures (code, username) VALUES (%s, %s)", who)
        raise HTTPException(401, problem)
    token, (ip, device) = new_token(), visitor(request)
    with transaction(pool) as db:
        # Of two people who use the same code at once, only the first gets in.
        if step and not db.execute(
            "UPDATE panel_users SET totp_step = %s WHERE id = %s AND totp_step < %s", (step, user["id"], step),
        ).rowcount:
            raise HTTPException(401, "This code was used before. Wait for the next one.")
        db.execute("DELETE FROM login_failures WHERE code = %s AND username = %s", who)
        db.execute("DELETE FROM panel_sessions WHERE expires_at < now()")
        db.execute(
            "INSERT INTO panel_sessions (token_hash, user_id, ip, expires_at) "
            "VALUES (%s, %s, %s, now() + make_interval(hours => %s))",
            (token_hash(token), user["id"], ip, SESSION_HOURS),
        )
        db.execute(
            "INSERT INTO panel_log (user_id, action, details, ip) VALUES (%s, 'Signed in', "
            "jsonb_build_object('device', %s::text), %s)", (user["id"], device, ip))
    response.set_cookie(
        "panel", token, max_age=SESSION_HOURS * 3600, httponly=True, samesite="strict",
        secure=os.environ.get("INSECURE_COOKIES") != "1",
    )


@app.post("/api/logout", status_code=204)
def logout(member: SignedIn, response: Response, panel: Annotated[str, Cookie()]):
    member.db.execute("DELETE FROM panel_sessions WHERE token_hash = %s", (token_hash(panel),))
    member.log("Signed out")
    response.delete_cookie("panel")


@app.get("/api/me")
def me(member: SignedIn):
    row = member.db.execute(
        "SELECT u.id, u.username, u.name, r.name AS role, u.totp IS NOT NULL AS two_steps "
        "FROM panel_users u JOIN panel_roles r ON r.id = u.role_id WHERE u.id = %s", (member.user_id,),
    ).fetchone()
    return {**row, "permissions": sorted(member.permissions)}


class OwnPassword(BaseModel):
    current: str
    new: Password


def check_own_password(member: SignedIn, password: str) -> None:
    stored = member.db.execute(
        "SELECT password_hash FROM panel_users WHERE id = %s", (member.user_id,)).fetchone()["password_hash"]
    if not password_matches(stored, password):
        raise HTTPException(400, "Your current password is wrong")


@app.post("/api/me/password", status_code=204)
def change_own_password(body: OwnPassword, member: SignedIn, panel: Annotated[str, Cookie()]):
    check_own_password(member, body.current)
    member.db.execute(
        "UPDATE panel_users SET password_hash = %s WHERE id = %s", (hash_password(body.new), member.user_id))
    member.db.execute(
        "DELETE FROM panel_sessions WHERE user_id = %s AND token_hash <> %s", (member.user_id, token_hash(panel)))
    member.log("Changed their own password")


@app.get("/api/me/two-steps")
def offer_two_steps(member: SignedIn):
    """A new secret for an authenticator app. Nothing changes until a code from it comes back."""
    return {"secret": base64.b32encode(secrets.token_bytes(20)).decode()}


class TwoSteps(BaseModel):
    password: str
    secret: str | None = None  # empty turns it off
    code: str = ""


@app.post("/api/me/two-steps", status_code=204)
def set_two_steps(body: TwoSteps, member: SignedIn):
    check_own_password(member, body.password)
    sealed, step = None, 0
    if body.secret:
        try:
            step = matching_step(body.secret, body.code, 0)
        except ValueError:
            step = None
        if step is None:
            raise HTTPException(400, "This code does not match. Check the clock of your phone.")
        sealed = vault.encrypt(f"totp:{member.user_id}", body.secret)
    member.db.execute(
        "UPDATE panel_users SET totp = %s, totp_step = %s WHERE id = %s", (sealed, step, member.user_id))
    member.log("Turned on codes at sign-in" if sealed else "Turned off codes at sign-in")


@app.get("/api/health")
def health(request: Request):
    with transaction(request.app.state.pool) as db:
        db.execute("SELECT 1")
    return {"ok": True}


SCREENS = Path(os.environ.get("SCREENS_DIR", Path(__file__).parents[3] / "frontend" / "dist"))
if SCREENS.is_dir():
    @app.get("/")
    def screens():
        return FileResponse(SCREENS / "panel.html")

    @app.get("/icon.svg")
    def icon():
        return FileResponse(SCREENS / "icon.svg")

    app.mount("/assets", StaticFiles(directory=SCREENS / "assets"))
