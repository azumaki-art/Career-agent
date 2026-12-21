import asyncio

import bcrypt


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("ascii")


# 未登録でも登録済みと同じコストで照合する。ダミー値の生成は起動時の1回だけ。
_DUMMY_HASH = hash_password("unused-dummy-password")


async def verify_password(plain_password: str, hashed_password: str | None) -> bool:
    target = _DUMMY_HASH if hashed_password is None else hashed_password
    matches = await asyncio.to_thread(
        bcrypt.checkpw, plain_password.encode("utf-8"), target.encode("ascii")
    )
    return hashed_password is not None and matches
