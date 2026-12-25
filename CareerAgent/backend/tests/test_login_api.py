import os
import secrets
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.database import get_db
from app.main import app
from app.models.user import Base, User
from app.services.token_service import decode_access_token


class LoginTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(patch.dict(os.environ, SECRET_KEY=secrets.token_hex(32)))
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        self.addAsyncCleanup(engine.dispose)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        self.sessions = async_sessionmaker(engine)

        async def test_db():
            async with self.sessions() as db:
                yield db

        self.enterContext(patch.dict(app.dependency_overrides, {get_db: test_db}))
        self.client = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
        self.addAsyncCleanup(self.client.aclose)
        self.form = {"username": "Toki@example.com", "password": "Sample-Pass-123!"}
        registered = await self.client.post("/api/v1/auth/register", json={
            "email": self.form["username"],
            "password": self.form["password"],
            "display_name": "toki",
        })
        self.assertEqual(registered.status_code, 201)
        self.user_id = registered.json()["id"]

    async def login(self, **overrides):
        return await self.client.post("/api/v1/auth/login", data={**self.form, **overrides})

    async def test_registered_user_receives_signed_token(self):
        response = await self.login()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        body = response.json()
        self.assertEqual(set(body), {"token_type", "access_token"})
        self.assertEqual(body["token_type"], "bearer")
        claims = decode_access_token(body["access_token"])
        self.assertEqual(claims.sub, self.user_id)
        self.assertEqual(claims.exp - claims.iat, 1800)

    async def test_failed_attempts_share_one_response(self):
        wrong = await self.login(password="wrong")
        unknown = await self.login(username="unknown@example.com")
        async with self.sessions.begin() as db:
            await db.execute(update(User).values(is_active=False))
        inactive = await self.login()
        for response in [wrong, unknown, inactive]:
            self.assertEqual(response.status_code, 401)
            self.assertEqual(response.json(), wrong.json())
            self.assertEqual(set(response.json()), {"detail"})
            self.assertNotIn(self.form["password"], response.text)

    async def auth_headers(self):
        result = await self.login()
        self.assertEqual(result.status_code, 200)
        return {"Authorization": "Bearer " + result.json()["access_token"]}

    async def test_me_returns_only_current_user_public_fields(self):
        headers = await self.auth_headers()
        response = await self.client.get("/api/v1/auth/me", headers=headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertEqual(response.json()["id"], self.user_id)
        self.assertEqual(set(response.json()), {"id", "email", "display_name", "is_active", "created_at"})

    async def test_me_rechecks_state_on_each_request(self):
        headers = await self.auth_headers()
        url = "/api/v1/auth/me"
        missing = await self.client.get(url)
        invalid = await self.client.get(url, headers={"Authorization": "Bearer invalid"})
        async with self.sessions.begin() as db:
            await db.execute(update(User).values(is_active=False))
        disabled = await self.client.get(url, headers=headers)
        async with self.sessions.begin() as db:
            await db.execute(delete(User))
        removed = await self.client.get(url, headers=headers)
        for response in [missing, invalid, disabled, removed]:
            self.assertEqual(response.status_code, 401)
            self.assertEqual(response.headers["WWW-Authenticate"], "Bearer")
            self.assertEqual(response.json(), missing.json())

    async def test_me_propagates_database_failures(self):
        headers = await self.auth_headers()
        with patch("sqlalchemy.ext.asyncio.AsyncSession.get", side_effect=SQLAlchemyError()):
            with self.assertRaises(SQLAlchemyError):
                await self.client.get("/api/v1/auth/me", headers=headers)
