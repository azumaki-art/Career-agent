from fastapi import Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.models.user import User
from app.services.token_service import InvalidAccessTokenError
from app.services.user_service import resolve_current_user

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="api/v1/auth/login", auto_error=False)


async def get_current_user(
    token: str | None = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    try:
        if not token:
            raise InvalidAccessTokenError()
        return await resolve_current_user(db, token)
    except InvalidAccessTokenError:
        raise HTTPException(
            status_code=401,
            detail="認証できません。再度ログインしてください。",
            headers={"WWW-Authenticate": "Bearer"},
        ) from None
