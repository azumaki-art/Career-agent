import asyncio
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

import bcrypt
from asyncpg.exceptions import UniqueViolationError
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.database import get_db
from app.main import app
from app.models.user import Base, User
from app.schemas.user import UserCreate
from app.services.user_service import UserAlreadyExistsError, register_user


class RegistrationTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        self.addAsyncCleanup(engine.dispose)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        self.sessions = async_sessionmaker(engine)
        self.data = UserCreate(
            email="Toki@example.com", password="ExamplePass123!", display_name="toki"
        )

        async def test_db():
            async with self.sessions() as db:
                yield db

        app.dependency_overrides[get_db] = test_db
        self.addCleanup(app.dependency_overrides.pop, get_db)
        self.client = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
        self.addAsyncCleanup(self.client.aclose)

    async def count_users(self):
        async with self.sessions() as db:
            return await db.scalar(select(func.count()).select_from(User))

    async def post(self, **overrides):
        return await self.client.post(
            "/api/v1/auth/register", json={**self.data.model_dump(), **overrides}
        )

    async def test_created_and_public_fields_only(self):
        response = await self.post()
        self.assertEqual(response.status_code, 201)
        public = response.json()
        self.assertEqual(set(public), {"id", "email", "display_name", "is_active", "created_at"})
        self.assertEqual(public["email"], "toki@example.com")
        self.assertEqual(await self.count_users(), 1)

    async def test_duplicate(self):
        self.assertEqual((await self.post()).status_code, 201)
        self.assertEqual((await self.post(email="TOKI@example.com")).status_code, 409)
        self.assertEqual(await self.count_users(), 1)

    async def test_hash_matches(self):
        await self.post()
        async with self.sessions() as db:
            saved = await db.scalar(select(User.password_hash))
        self.assertNotEqual(saved, self.data.password)
        self.assertTrue(await asyncio.to_thread(
            bcrypt.checkpw, self.data.password.encode(), saved.encode()
        ))

    async def test_db_failure_after_insert_rolls_back(self):
        async with self.sessions() as db:
            with patch.object(db, "refresh", side_effect=SQLAlchemyError("read failed")):
                with self.assertRaises(SQLAlchemyError):
                    await register_user(db, self.data)
            self.assertFalse(db.in_transaction())
        self.assertEqual(await self.count_users(), 0)

    async def test_simulated_postgres_constraint_errors(self):
        # 事前検索を通過した直後に別の登録が確定した場合の例外を再現する。
        for constraint, expected in [
            ("uq_users_email", UserAlreadyExistsError), ("users_pkey", IntegrityError)
        ]:
            with self.subTest(constraint=constraint):
                cause = UniqueViolationError()
                cause.constraint_name = constraint
                adapter_error = Exception()
                adapter_error.__cause__ = cause
                error = IntegrityError("INSERT", {}, adapter_error)
                async with self.sessions() as db:
                    with patch.object(db, "flush", side_effect=error):
                        with self.assertRaises(expected):
                            await register_user(db, self.data)
                    self.assertFalse(db.in_transaction())
                self.assertEqual(await self.count_users(), 0)

    async def test_invalid_password_is_not_echoed(self):
        password = "あ" * 25
        response = await self.post(password=password)
        self.assertEqual(response.status_code, 422)
        self.assertNotIn(password, str(response.json()))
        self.assertEqual(await self.count_users(), 0)
