import os
import secrets
from datetime import UTC, datetime, timedelta
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch
from uuid import UUID

from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.database import get_db
from app.main import app
from app.models.user import Base, User
from app.schemas.user import DisplayNameUpdate, PasswordChange
from app.services.token_service import InvalidAccessTokenError, create_access_token, decode_access_token
from app.services.user_service import change_password, logout_all_sessions, update_display_name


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

    async def test_display_name_saved_and_same_token_still_works(self):
        headers = await self.auth_headers()
        url = "/api/v1/auth/me"
        before = (await self.client.get(url, headers=headers)).json()
        expected = {**before, "display_name": "山田 太郎"}
        response = await self.client.patch(
            url, headers=headers, json={"display_name": "　山田 太郎  "}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), expected)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertEqual((await self.client.get(url, headers=headers)).json(), expected)
        with patch("sqlalchemy.ext.asyncio.AsyncSession.commit") as commit:
            repeated = await self.client.patch(
                url, headers=headers, json={"display_name": " 山田 太郎 "}
            )
            self.assertEqual(repeated.json(), expected)
            commit.assert_not_awaited()

    async def test_display_name_guardrails(self):
        headers = await self.auth_headers()
        url = "/api/v1/auth/me"
        missing = await self.client.patch(url, json={"display_name": "new"})
        self.assertEqual(missing.status_code, 401)
        for invalid in [
            {}, {"display_name": None}, {"display_name": "  　"}, {"display_name": "名" * 101},
            {"display_name": "a\x00b"}, {"display_name": "new", "token_version": 42},
            {"display_name": "new", "id": str(UUID(int=2))},
        ]:
            with self.subTest(payload=invalid):
                result = await self.client.patch(url, headers=headers, json=invalid)
                self.assertEqual(result.status_code, 422)
        self.assertEqual((await self.client.get(url, headers=headers)).json()["display_name"], "toki")
        for size in (1, 100):
            name = "名" * size
            result = await self.client.patch(url, headers=headers, json={"display_name": f" {name} "})
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json()["display_name"], name)

    async def test_display_name_is_scoped_to_current_account(self):
        other_id = UUID(int=2)
        async with self.sessions.begin() as db:
            db.add(User(id=other_id, email="other@example.com", password_hash="test",
                        display_name="other"))
        result = await self.client.patch(
            "/api/v1/auth/me", headers=await self.auth_headers(), json={"display_name": "updated"}
        )
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["id"], self.user_id)
        async with self.sessions() as db:
            other = await db.get(User, other_id)
            self.assertEqual(other.display_name, "other")

    async def test_display_name_rollback_and_original_exception(self):
        async with self.sessions() as db:
            user = await db.get(User, UUID(self.user_id))
            failure = SQLAlchemyError("commit failed")

            async def fail_after_flush():
                await db.flush()
                raise failure

            with patch.object(db, "commit", side_effect=fail_after_flush):
                with self.assertRaises(SQLAlchemyError) as caught:
                    await update_display_name(db, user, DisplayNameUpdate(display_name="new"))
            self.assertIs(caught.exception, failure)
            self.assertFalse(db.in_transaction())
        async with self.sessions() as db:
            self.assertEqual((await db.get(User, UUID(self.user_id))).display_name, "toki")

    async def test_display_name_rejects_stale_authentication(self):
        async with self.sessions() as db:
            user = await db.get(User, UUID(self.user_id))
            async with self.sessions.begin() as other:
                await other.execute(update(User).where(User.id == UUID(self.user_id)).values(token_version=2))
            with self.assertRaises(InvalidAccessTokenError):
                await update_display_name(db, user, DisplayNameUpdate(display_name="stale"))
            self.assertFalse(db.in_transaction())
        async with self.sessions() as db:
            self.assertEqual((await db.get(User, UUID(self.user_id))).display_name, "toki")

    async def test_password_change_rejects_old_session_and_password(self):
        headers = await self.auth_headers()
        data = {"current_password": self.form["password"], "new_password": "NextPass-456!"}
        changed = await self.client.post("/api/v1/auth/password", headers=headers, json=data)
        self.assertEqual(changed.status_code, 204)
        self.assertEqual(changed.content, b"")
        self.assertEqual((await self.client.get("/api/v1/auth/me", headers=headers)).status_code, 401)
        self.assertEqual((await self.login()).status_code, 401)
        login = await self.login(password=data["new_password"])
        self.assertEqual(login.status_code, 200)
        token = login.json()["access_token"]
        self.assertEqual(decode_access_token(token).ver, 2)
        me = await self.client.get("/api/v1/auth/me", headers={"Authorization": "Bearer " + token})
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.json()["id"], self.user_id)

    async def test_password_failure_does_not_change_session_or_credentials(self):
        headers = await self.auth_headers()
        old = self.form["password"]
        url = "/api/v1/auth/password"
        valid = {"current_password": old, "new_password": "NextPass-456!"}
        self.assertEqual((await self.client.post(url, json=valid)).status_code, 401)
        for current, new, status in [
            ("wrong", "wrong", 400), (old, old, 400), (old, "あ" * 25, 422)
        ]:
            response = await self.client.post(url, headers=headers, json={
                "current_password": current, "new_password": new
            })
            self.assertEqual(response.status_code, status)
            self.assertNotIn(current, str(response.json()))
            self.assertNotIn(new, str(response.json()))
        self.assertEqual((await self.client.get("/api/v1/auth/me", headers=headers)).status_code, 200)
        self.assertEqual((await self.login()).status_code, 200)

    async def test_password_commit_failure_rolls_back_hash_and_version(self):
        async with self.sessions() as db:
            user = await db.get(User, UUID(self.user_id))
            before = user.password_hash, user.token_version
            change = PasswordChange(current_password=self.form["password"], new_password="Next123!")

            async def fail_after_flush():
                await db.flush()
                raise SQLAlchemyError("Commit failed")

            with patch.object(db, "commit", side_effect=fail_after_flush):
                with self.assertRaises(SQLAlchemyError):
                    await change_password(db, user, change)
            self.assertFalse(db.in_transaction())
        async with self.sessions() as db:
            user = await db.get(User, UUID(self.user_id))
            self.assertEqual((user.password_hash, user.token_version), before)

    async def test_password_change_cannot_overwrite_a_newer_change(self):
        async with self.sessions() as first, self.sessions() as second:
            user1 = await first.get(User, UUID(self.user_id))
            user2 = await second.get(User, UUID(self.user_id))
            old = self.form["password"]
            await change_password(first, user1, PasswordChange(current_password=old, new_password="Won1!"))
            with self.assertRaises(InvalidAccessTokenError):
                await change_password(second, user2, PasswordChange(current_password=old, new_password="Lost2!"))
            self.assertFalse(second.in_transaction())
        self.assertEqual((await self.login(password="Won1!")).status_code, 200)

    async def test_logout_all_only_revokes_current_accounts_existing_tokens(self):
        pc = await self.auth_headers()
        async with self.sessions.begin() as db:
            owner = await db.get(User, UUID(self.user_id))
            # 同じ秒に発行すると JWT が同一になるため、スマホの発行時刻をずらす。
            with patch("app.services.token_service.datetime") as clock:
                clock.now.return_value = datetime.now(UTC) - timedelta(minutes=1)
                phone = {"Authorization": "Bearer " + create_access_token(owner)}
            other = User(email="other@example.com", password_hash="test", display_name="other")
            db.add(other)
            await db.flush()
            other_headers = {"Authorization": "Bearer " + create_access_token(other)}

        self.assertNotEqual(pc, phone)
        me = "/api/v1/auth/me"
        self.assertEqual((await self.client.get(me, headers=phone)).status_code, 200)
        url = "/api/v1/auth/logout-all"
        response = await self.client.post(url, headers=pc)
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.content, b"")
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        for headers in (pc, phone):
            self.assertEqual((await self.client.get(me, headers=headers)).status_code, 401)
        self.assertEqual((await self.client.get(me, headers=other_headers)).status_code, 200)

        fresh = await self.auth_headers()
        repeated = await self.client.post(url, headers=pc)
        self.assertEqual(repeated.status_code, 401)
        self.assertEqual((await self.client.get(me, headers=fresh)).status_code, 200)
        async with self.sessions() as db:
            self.assertEqual((await db.get(User, UUID(self.user_id))).token_version, 2)

    async def test_logout_all_requires_authentication(self):
        for headers in ({}, {"Authorization": "Bearer invalid"}):
            response = await self.client.post("/api/v1/auth/logout-all", headers=headers)
            self.assertEqual(response.status_code, 401)
            self.assertEqual(response.headers["WWW-Authenticate"], "Bearer")
        async with self.sessions() as db:
            self.assertEqual((await db.get(User, UUID(self.user_id))).token_version, 1)

    async def test_logout_all_conflict_after_authentication_returns_401(self):
        headers = await self.auth_headers()

        async def finish_another_logout_first(db, user):
            # 同じ版で認証した2件のうち、別のセッションが先に確定する。
            async with self.sessions() as other:
                await logout_all_sessions(other, await other.get(User, user.id))
            await logout_all_sessions(db, user)

        with patch("app.api.auth.logout_all_sessions", finish_another_logout_first):
            response = await self.client.post("/api/v1/auth/logout-all", headers=headers)
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.headers["WWW-Authenticate"], "Bearer")
        async with self.sessions() as db:
            self.assertEqual((await db.get(User, UUID(self.user_id))).token_version, 2)

    async def test_logout_all_database_failure_preserves_session(self):
        headers = await self.auth_headers()
        async with self.sessions() as db:
            user = await db.get(User, UUID(self.user_id))
            failure = SQLAlchemyError("commit failed")

            async def fail_after_flush():
                await db.flush()
                raise failure

            with patch.object(db, "commit", side_effect=fail_after_flush):
                with self.assertRaises(SQLAlchemyError) as caught:
                    await logout_all_sessions(db, user)
            self.assertIs(caught.exception, failure)
            self.assertFalse(db.in_transaction())
        self.assertEqual((await self.client.get("/api/v1/auth/me", headers=headers)).status_code, 200)
