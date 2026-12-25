from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class AccessTokenClaims(BaseModel):
    """対象者、発行時刻・有効期限（Unix 秒）、発行時点の認証情報の版。"""

    model_config = ConfigDict(extra="forbid", strict=True)

    sub: str
    iat: int
    exp: int
    ver: int = Field(default=1, ge=1)


class TokenResponse(BaseModel):
    access_token: str = Field(repr=False)
    token_type: Literal["bearer"] = "bearer"
