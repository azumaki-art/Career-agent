import os
from datetime import UTC, datetime

import jwt
from pydantic import ValidationError

from app.models.user import User
from app.schemas.token import AccessTokenClaims

ALGORITHM = "HS256"
ACCESS_TOKEN_TTL_MINUTES = 30


class InvalidAccessTokenError(Exception):
    pass


def build_access_claims(
    user: User,
    *,
    now: datetime,
    ttl_minutes: int,
) -> AccessTokenClaims:
    """発行時点の版を含め、パスワード変更後に旧トークンを識別できるようにする。"""
    if ttl_minutes <= 0:
        raise ValueError("ttl_minutes must be greater than 0")
    if now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    if user.id is None or user.token_version is None:
        raise ValueError("user must have a persisted ID and token version")

    iat = int(now.timestamp())
    # Unix 秒にそろえてから加算すると、夏時間の切り替えをまたいでも経過時間が一定になる。
    exp = iat + ttl_minutes * 60
    return AccessTokenClaims(sub=str(user.id), iat=iat, exp=exp, ver=user.token_version)


def _signing_key() -> bytes:
    key = os.environ.get("SECRET_KEY", "").strip().encode("utf-8")
    if len(key) < 32:
        raise RuntimeError("SECRET_KEY must contain at least 32 random bytes")
    return key


def create_access_token(user: User) -> str:
    claims = build_access_claims(
        user, now=datetime.now(UTC), ttl_minutes=ACCESS_TOKEN_TTL_MINUTES
    )
    return jwt.encode(claims.model_dump(), _signing_key(), algorithm=ALGORITHM)


def decode_access_token(token: str) -> AccessTokenClaims:
    """署名と有効期限を検証し、必須項目が揃ったクレームを返す。"""
    try:
        payload = jwt.decode(
            token,
            _signing_key(),
            algorithms=[ALGORITHM],
            options={"require": ["sub", "iat", "exp", "ver"]},
        )
        return AccessTokenClaims.model_validate(payload)
    except (jwt.InvalidTokenError, ValidationError) as error:
        raise InvalidAccessTokenError() from error
