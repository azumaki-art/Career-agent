from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.user import User
from app.schemas.token import TokenResponse
from app.schemas.user import UserCreate, UserLogin, UserResponse
from app.services.token_service import create_access_token
from app.services.user_service import (
    InvalidCredentialsError,
    UserAlreadyExistsError,
    UserInactiveError,
    authenticate_user,
    register_user,
)

router = APIRouter(prefix="/auth")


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
