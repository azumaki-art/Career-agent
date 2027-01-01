import asyncio
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.exc import StaleDataError

from app.core.security import hash_password, verify_password
from app.models.user import User
from app.schemas.user import DisplayNameUpdate, PasswordChange, UserCreate, UserLogin, UserResponse
from app.services.token_service import InvalidAccessTokenError, decode_access_token


class UserAlreadyExistsError(Exception):
    pass


class InvalidCredentialsError(Exception):
    pass


class UserInactiveError(Exception):
    pass


class PasswordReuseError(Exception):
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


async def resolve_current_user(db: AsyncSession, token: str) -> User:
    """リクエストごとのセッションで、発行後の削除・無効化を確認する。"""
    claims = decode_access_token(token)
    try:
        user_id = UUID(claims.sub)
    except ValueError as error:
        raise InvalidAccessTokenError("Invalid user ID") from error

    user = await db.get(User, user_id)
    if user is None:
        raise InvalidAccessTokenError("User not found")
    if not user.is_active:
        raise InvalidAccessTokenError("User account is inactive")
    if user.token_version != claims.ver:
        raise InvalidAccessTokenError("Token is no longer current")
    return user


async def change_password(db: AsyncSession, user: User, data: PasswordChange) -> None:
    """認証時と同じセッションでパスワード変更と旧 JWT の失効を一緒に確定する。"""
    if not await verify_password(data.current_password, user.password_hash):
        raise InvalidCredentialsError()
    if data.current_password == data.new_password:
        raise PasswordReuseError()

    user.password_hash = await asyncio.to_thread(hash_password, data.new_password)
    user.token_version += 1
    await _commit_account_update(db)


async def logout_all_sessions(db: AsyncSession, user: User) -> None:
    """本人の発行済み JWT を、次の認証から全端末で拒否する。"""
    user.token_version += 1
    await _commit_account_update(db)


async def update_display_name(
    db: AsyncSession, user: User, data: DisplayNameUpdate
) -> UserResponse:
    """登録時と同じ規則で検証済みの表示名を、本人のアカウントにだけ反映する。"""
    if user.display_name == data.display_name:
        return UserResponse.model_validate(user)

    user.display_name = data.display_name
    # commit で ORM 属性が期限切れになる設定でも、更新後の読み直しを不要にする。
    response = UserResponse.model_validate(user)
    await _commit_account_update(db)
    return response


async def _commit_account_update(db: AsyncSession) -> None:
    """認証後に別の処理が JWT を失効させた場合は書き込まない。"""
    try:
        await db.commit()
    except StaleDataError as error:
        await db.rollback()
        # 別の変更が先に確定し、リクエストの認証時点の版が無効になった。
        raise InvalidAccessTokenError() from error
    except SQLAlchemyError:
        await db.rollback()
        raise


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
