from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.user import User
from app.schemas.token import TokenResponse
from app.schemas.user import DisplayNameUpdate, PasswordChange, UserCreate, UserLogin, UserResponse
from app.services.token_service import InvalidAccessTokenError, create_access_token
from app.services.user_service import (
    InvalidCredentialsError,
    PasswordReuseError,
    UserAlreadyExistsError,
    UserInactiveError,
    authenticate_user,
    change_password,
    logout_all_sessions,
    register_user,
    update_display_name,
)

router = APIRouter(prefix="/auth")


def _relogin_required() -> HTTPException:
    return HTTPException(
        401, "再度ログインしてください。", headers={"WWW-Authenticate": "Bearer"}
    )


@router.post("/register", response_model=UserResponse, status_code=201)
async def register(user_data: UserCreate, db: AsyncSession = Depends(get_db)):
    try:
        return await register_user(db, user_data)
    except UserAlreadyExistsError:
        raise HTTPException(409, "このメールアドレスは登録済みです") from None


@router.post("/login", response_model=TokenResponse)
async def login(
    response: Response,
    form: OAuth2PasswordRequestForm = Depends(),
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    """username 欄に登録済みのメールアドレスを指定する。"""
    try:
        credentials = UserLogin(email=form.username, password=form.password)
        user = await authenticate_user(db, credentials)
    except (ValidationError, InvalidCredentialsError, UserInactiveError):
        raise HTTPException(
            status_code=401,
            detail="メールアドレスまたはパスワードを確認してください",
            headers={"WWW-Authenticate": "Bearer"},
        ) from None

    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    return TokenResponse(access_token=create_access_token(user))


@router.get("/me", response_model=UserResponse)
async def me(response: Response, user: User = Depends(get_current_user)) -> UserResponse:
    """認証された本人の公開項目だけを返す。"""
    response.headers["Cache-Control"] = "no-store"
    return UserResponse.model_validate(user)


@router.patch("/me", response_model=UserResponse)
async def edit_display_name(
    data: DisplayNameUpdate,
    response: Response,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> UserResponse:
    """ログイン中の本人の表示名を更新する。"""
    response.headers["Cache-Control"] = "no-store"
    try:
        return await update_display_name(db, user, data)
    except InvalidAccessTokenError:
        raise _relogin_required() from None


@router.post("/password", status_code=204)
async def update_password(
    data: PasswordChange,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """変更成功後は全端末で再ログインする。"""
    try:
        await change_password(db, user, data)
    except InvalidCredentialsError:
        raise HTTPException(400, "現在のパスワードを確認してください") from None
    except PasswordReuseError:
        raise HTTPException(400, "現在と異なるパスワードを指定してください") from None
    except InvalidAccessTokenError:
        raise _relogin_required() from None
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.post("/logout-all", status_code=204)
async def logout_all(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """現在の端末を含め、ログイン中の本人を全端末からログアウトさせる。"""
    try:
        await logout_all_sessions(db, user)
    except InvalidAccessTokenError:
        raise _relogin_required() from None
    return Response(status_code=204, headers={"Cache-Control": "no-store"})
