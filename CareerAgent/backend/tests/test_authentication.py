import asyncio
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.security import hash_password, verify_password
from app.models.user import Base, User
from app.schemas.user import UserCreate, UserLogin
from app.services.user_service import (
    InvalidCredentialsError,
    UserInactiveError,
    authenticate_user,
    register_user,
)


class AuthenticationTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        self.addAsyncCleanup(engine.dispose)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        self.sessions = async_sessionmaker(engine)
        self.credentials = UserLogin(email="Toki@example.com", password="ExamplePass123!")

    async def add_account(self, *, active=True):
        password_hash = await asyncio.to_thread(hash_password, self.credentials.password)
        async with self.sessions.begin() as db:
            db.add(User(
                email=self.credentials.email,
                display_name="toki",
                password_hash=password_hash,
                is_active=active,
            ))

    async def test_registered_user_can_log_in(self):
        registration = UserCreate(
            email="TOKI@example.com", password=self.credentials.password, display_name="toki"
        )
        async with self.sessions() as db:
            created = await register_user(db, registration)
        async with self.sessions() as db:
            user = await authenticate_user(db, self.credentials)
            self.assertIsInstance(user, User)
            self.assertEqual(user.id, created.id)
            self.assertTrue(user.is_active)

    async def test_wrong_password(self):
        await self.add_account()
        wrong = UserLogin(email=self.credentials.email, password="wrong")
        async with self.sessions() as db:
            with self.assertRaises(InvalidCredentialsError):
                await authenticate_user(db, wrong)

    async def test_unknown_email_still_checks_password(self):
        async with self.sessions() as db:
            with patch("app.core.security.bcrypt.checkpw", return_value=True) as check:
                with self.assertRaises(InvalidCredentialsError):
                    await authenticate_user(db, self.credentials)
                check.assert_called_once()

    async def test_inactive_account(self):
        await self.add_account(active=False)
        async with self.sessions() as db:
            with self.assertRaises(UserInactiveError):
                await authenticate_user(db, self.credentials)

    async def test_bad_password_takes_priority_over_inactive_state(self):
        await self.add_account(active=False)
        wrong = UserLogin(email=self.credentials.email, password="wrong")
        async with self.sessions() as db:
            with self.assertRaises(InvalidCredentialsError):
                await authenticate_user(db, wrong)

    async def test_database_failure_propagates(self):
        async with self.sessions() as db:
            error = SQLAlchemyError("read failure")
            with patch.object(db, "scalar", side_effect=error):
                with self.assertRaises(SQLAlchemyError) as caught:
                    await authenticate_user(db, self.credentials)
            self.assertIs(caught.exception, error)

    async def test_dummy_match_never_authenticates(self):
        with patch("app.core.security.bcrypt.checkpw", return_value=True) as check:
            self.assertFalse(await verify_password("example", None))
            check.assert_called_once()
