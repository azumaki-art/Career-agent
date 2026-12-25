from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class AccessTokenClaims(BaseModel):
    """アクセストークンの対象者と、Unix 秒で表した発行時刻・有効期限。"""

    model_config = ConfigDict(extra="forbid", strict=True)

    sub: str
    iat: int
    exp: int


class TokenResponse(BaseModel):
    access_token: str = Field(repr=False)
    token_type: Literal["bearer"] = "bearer"
