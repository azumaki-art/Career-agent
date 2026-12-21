"""Task-003  認証済みの User から JWT 用のクレームを作成する練習。"""

from datetime import datetime, timedelta

from pydantic import BaseModel, ConfigDict

from app.models.user import User


class AccessTokenClaims(BaseModel):
    """JWT に含める項目だけを宣言する。時刻は Unix 秒で表す。"""

    model_config = ConfigDict(extra="forbid", strict=True)

    sub: str
    iat: int
    exp: int


def build_access_claims(
    user: User,
    *,
    now: datetime,
    ttl_minutes: int,
) -> AccessTokenClaims:
    """認証済みの user には保存済みの UUID があるものとする。

    now はタイムゾーン付きの発行時刻、ttl_minutes は有効期間（分）。
    タイムゾーンがない場合や有効期間が 0 以下の場合は ValueError を送出する。
    """
    # TODO: この関数の中身を実装しましょう。
    raise NotImplementedError
