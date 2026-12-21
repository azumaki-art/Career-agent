from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.schemas.user import UserCreate, UserResponse
from app.services.user_service import UserAlreadyExistsError, register_user

router = APIRouter(prefix="/auth")


@router.post("/register", response_model=UserResponse, status_code=201)
async def register(user_data: UserCreate, db: AsyncSession = Depends(get_db)):
    try:
        return await register_user(db, user_data)
    except UserAlreadyExistsError:
        raise HTTPException(409, "このメールアドレスは登録済みです") from None
