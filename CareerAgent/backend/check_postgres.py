"""CareerAgent 専用の使い捨て PostgreSQL で登録・認証・競合を検証する。"""

import asyncio
from contextlib import contextmanager
import os
from pathlib import Path
import re
import secrets
import subprocess
import time
from unittest.mock import patch
from uuid import UUID

from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, text, update

from app.api import auth
from app.core.database import session_factory
from app.main import app
from app.models.user import User
from app.services import user_service

ROOT = Path(__file__).resolve().parent
REPORT = ROOT.parent / "postgres-check.log"
DOCKER = ["docker", "--context", "desktop-linux"]


def report(message):
    print(message, flush=True)
    with REPORT.open("a", encoding="utf-8") as log:
        print(message, file=log)


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def docker(*args):
    result = subprocess.run([*DOCKER, *args], capture_output=True, text=True,
                            encoding="utf-8", errors="replace", check=True)
    return result.stdout.strip()


@contextmanager
def test_database():
    name = "careeragent-check-" + secrets.token_hex(6)
    endpoint = docker("context", "inspect", "desktop-linux", "--format", "{{.Endpoints.docker.Host}}")
    require(endpoint == "npipe:////./pipe/dockerDesktopLinuxEngine", "Unexpected Docker context")
    report("Starting temporary PostgreSQL: " + name)
    settings = {
        "POSTGRES_DB": "career_check", "POSTGRES_USER": "career_check",
        "POSTGRES_HOST": "127.0.0.1", "POSTGRES_PASSWORD": secrets.token_hex(32),
        "SECRET_KEY": secrets.token_hex(32),
    }
    with patch.dict(os.environ, settings):
        container = docker(
            "run", "--rm", "-d", "--name", name,
            "--tmpfs", "/var/lib/postgresql/data:rw,size=256m",
            "--publish", "127.0.0.1::5432",
            "-e", "POSTGRES_USER", "-e", "POSTGRES_DB", "-e", "POSTGRES_PASSWORD",
            "pgvector/pgvector:pg16",
        )
        require(re.fullmatch("[0-9a-f]{64}", container), "Unexpected Docker container ID")
        try:
            binding = docker("port", container, "5432/tcp")
            match = re.fullmatch(r"127\.0\.0\.1:(\d+)", binding)
            require(match and 1024 <= int(match[1]) <= 65535 and match[1] != "5432",
                    "Unexpected host port. No database connection attempted.")
            os.environ["POSTGRES_PORT"] = match[1]
            report("Temporary binding: " + binding)
            for _ in range(45):
                ready = subprocess.run(
                    [*DOCKER, "exec", container, "pg_isready", "-h", "127.0.0.1",
                     "-U", "career_check", "-d", "career_check", "-t", "1"],
                    capture_output=True,
                )
                if ready.returncode == 0:
                    break
                time.sleep(1)
            else:
                raise RuntimeError("PostgreSQL did not become ready")
            yield
        finally:
            docker("stop", "--time", "10", container)
            report("Stopped temporary container (--rm): " + name)


async def login_and_check_user(client, email, password, uid):
    login = await client.post("/api/v1/auth/login", data={"username": email, "password": password})
    require(login.status_code == 200, "Login failed")
    headers = {"Authorization": "Bearer " + login.json()["access_token"]}
    me = await client.get("/api/v1/auth/me", headers=headers)
    require(me.status_code == 200 and me.json()["id"] == uid, "Wrong current user")
    return headers


async def check_concurrent_logout(client, headers):
    barrier = asyncio.Barrier(2)

    async def concurrent_logout(db, user):
        # 両方が同じ版で認証を済ませてから UPDATE を競合させる。
        await barrier.wait()
        await user_service.logout_all_sessions(db, user)

    async with asyncio.timeout(30):
        with patch.object(auth, "logout_all_sessions", concurrent_logout):
            replies = await asyncio.gather(
                client.post("/api/v1/auth/logout-all", headers=headers),
                client.post("/api/v1/auth/logout-all", headers=headers),
            )
    codes = sorted(reply.status_code for reply in replies)
    require(codes == [204, 401], f"Unexpected logout results: {codes}")
    previous = await client.get("/api/v1/auth/me", headers=headers)
    require(previous.status_code == 401, "Pre-logout token was not rejected")


async def check_api(sessions):
    async with sessions() as db:
        row = (await db.execute(text(
            "SELECT current_database(), current_user, current_setting('server_version_num')::int, "
            "(SELECT extversion FROM pg_extension WHERE extname='vector'), "
            "(SELECT version_num FROM alembic_version)"
        ))).one()
        require(row[0:2] == ("career_check", "career_check") and row[2] // 10000 == 16,
                "Unexpected database")
        require(row[3] and row[4], "Missing vector or Alembic revision")
        report(f"PASS PostgreSQL 16 / pgvector {row[3]} / Alembic {row[4]}")

    form = {"email": "race@example.com", "password": secrets.token_hex(20), "display_name": "test"}
    original = user_service.get_user_by_email
    barrier = asyncio.Barrier(2)

    async def concurrent_lookup(db, email):
        # 両方が「未登録」を読んだ時点で待ち合わせ、DB の一意制約を必ず通す。
        user = await original(db, email)
        require(user is None, "Unexpected pre-existing user")
        await barrier.wait()
        return user

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        async with asyncio.timeout(30):
            with patch.object(user_service, "get_user_by_email", concurrent_lookup):
                replies = await asyncio.gather(
                    client.post("/api/v1/auth/register", json=form),
                    client.post("/api/v1/auth/register", json=form),
                )
        codes = sorted(reply.status_code for reply in replies)
        require(codes == [201, 409], f"Unexpected registration results: {codes}")
        uid = next(reply.json()["id"] for reply in replies if reply.status_code == 201)
        async with sessions() as db:
            count = await db.scalar(select(func.count()).select_from(User))
            require(count == 1, "Expected exactly one user")
        report("PASS concurrent registration: 201 + 409, one row")

        headers = await login_and_check_user(client, form["email"], form["password"], uid)
        report("PASS login and GET /me: 200")

        for name in ("　山田 太郎  ", "山田 太郎"):
            renamed = await client.patch(
                "/api/v1/auth/me", headers=headers, json={"display_name": name}
            )
            require(renamed.status_code == 200 and renamed.json()["display_name"] == "山田 太郎",
                    "Display name update failed")
        me = await client.get("/api/v1/auth/me", headers=headers)
        require(me.status_code == 200 and me.json()["id"] == uid
                and me.json()["display_name"] == "山田 太郎", "Updated name not persisted")
        report("PASS display name update and repeat with same token: 200")

        new_password = secrets.token_hex(20)
        changed = await client.post("/api/v1/auth/password", headers=headers, json={
            "current_password": form["password"], "new_password": new_password,
        })
        require(changed.status_code == 204, "Password change failed")
        previous = await client.get("/api/v1/auth/me", headers=headers)
        require(previous.status_code == 401, "Pre-change token was not rejected")
        headers = await login_and_check_user(client, form["email"], new_password, uid)
        report("PASS password change: 204, previous token: 401, new token: 200")

        await check_concurrent_logout(client, headers)
        headers = await login_and_check_user(client, form["email"], new_password, uid)
        report("PASS concurrent logout-all: 204 + 401, previous token: 401, re-login: 200")

        async with sessions.begin() as db:
            await db.execute(update(User).where(User.id == UUID(uid)).values(is_active=False))
        me = await client.get("/api/v1/auth/me", headers=headers)
        require(me.status_code == 401, "Disabled account was not rejected")
        report("PASS disabled account with previously valid token: 401")


async def verify():
    sessions = session_factory()
    try:
        await check_api(sessions)
    finally:
        await sessions.kw["bind"].dispose()
        session_factory.cache_clear()


def main():
    REPORT.write_text("", encoding="utf-8")
    try:
        with test_database():
            command.upgrade(Config(str(ROOT / "alembic.ini")), "head")
            asyncio.run(verify())
    except Exception as error:
        # トークン、接続 URL、SQL パラメータをログに含めない。
        report("FAIL " + type(error).__name__)
        if isinstance(error, subprocess.CalledProcessError):
            print(error.stderr.strip())
        elif type(error) is RuntimeError:
            print(str(error))
        return 1
    report("PASS CareerAgent PostgreSQL check")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
