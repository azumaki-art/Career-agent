from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import (
    AfterValidator, BaseModel, ConfigDict, EmailStr, Field, StringConstraints, field_validator,
)


def check_password_size(value: str) -> str:
    if len(value.encode("utf-8")) > 72:
        raise ValueError("パスワードはUTF-8で72バイト以内にしてください")
    return value


Password = Annotated[str, Field(min_length=1, repr=False), AfterValidator(check_password_size)]
DisplayName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[^\x00]+$")
]


class PasswordChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: Password
    new_password: Password


class UserLogin(BaseModel):
    email: EmailStr
    password: Password

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        # CareerAgent ではメールアドレス全体の大文字・小文字を区別しない。
        return value.lower()


class UserCreate(UserLogin):
    display_name: DisplayName


class DisplayNameUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: EmailStr
    display_name: str
    is_active: bool
    created_at: datetime
