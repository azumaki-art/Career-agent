import asyncio

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password, verify_password
from app.models.user import User
from app.schemas.user import UserCreate, UserLogin, UserResponse


class UserAlreadyExistsError(Exception):
    pass


class InvalidCredentialsError(Exception):
    pass


class UserInactiveError(Exception):
    pass


async def get_user_by_email(db: AsyncSession, email: str) -> User | None:
    return await db.scalar(select(User).where(User.email == email))


async def authenticate_user(db: AsyncSession, login_data: UserLogin) -> User:
    """認証したユーザーをトークン発行処理に渡す。APIには直接返さない。"""
    login_user = await get_user_by_email(db, login_data.email)
    stored_hash = login_user.password_hash if login_user is not None else None
    is_valid = await verify_password(
        plain_password=login_data.password,
        hashed_password=stored_hash,
    )

    if login_user is None or not is_valid:
        raise InvalidCredentialsError()
    if not login_user.is_active:
        raise UserInactiveError()
    return login_user


def is_duplicate_email_error(error: IntegrityError) -> bool:
    # SQLAlchemy の asyncpg アダプターが元の例外を __cause__ に保持する。
    original = error.orig
    cause = original.__cause__ or original
    return (
        getattr(cause, "sqlstate", None) == "23505"
        and getattr(cause, "constraint_name", None) == "uq_users_email"
    )


async def register_user(db: AsyncSession, user_data: UserCreate) -> UserResponse:
    """未使用のセッションを受け取り、1つのトランザクションで登録する。"""
    try:
        async with db.begin():
            existing_user = await get_user_by_email(db, user_data.email)
            if existing_user is not None:
                raise UserAlreadyExistsError()

            # bcrypt の計算中も他のリクエストを処理できるようにする。
            hashed_pwd = await asyncio.to_thread(hash_password, user_data.password)
            new_user = User(
                email=user_data.email,
                password_hash=hashed_pwd,
                display_name=user_data.display_name,
            )
            db.add(new_user)
            await db.flush()
            await db.refresh(new_user)
            # 公開項目の変換に失敗した場合も、確定前なら取り消せる。
            response = UserResponse.model_validate(new_user)
    except IntegrityError as error:
        if is_duplicate_email_error(error):
            raise UserAlreadyExistsError() from error
        raise

    return response
