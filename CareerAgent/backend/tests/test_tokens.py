import os
import secrets
from datetime import UTC, datetime, timedelta, timezone, tzinfo
from unittest import TestCase
from unittest.mock import patch
from uuid import UUID

import jwt

from app.models.user import User
from app.schemas.token import AccessTokenClaims
from app.services.token_service import (
    InvalidAccessTokenError,
    build_access_claims,
    create_access_token,
    decode_access_token,
)


class ClaimsTests(TestCase):
    def setUp(self):
        self.now = datetime.fromtimestamp(1_800_000_000, UTC)
        self.user = User(
            id=UUID("550e8400-e29b-41d4-a716-446655440000"),
            email="toki@example.com",
            password_hash="private",
            token_version=3,
        )

    def test_fixed_time_and_public_claims(self):
        for minutes, expected_exp in [(30, 1_800_001_800), (60, 1_800_003_600)]:
            with self.subTest(minutes=minutes):
                claims = build_access_claims(self.user, now=self.now, ttl_minutes=minutes)
                self.assertIsInstance(claims, AccessTokenClaims)
                self.assertEqual(claims.model_dump(), {
                    "sub": str(self.user.id),
                    "iat": 1_800_000_000,
                    "exp": expected_exp,
                    "ver": 3,
                })

    def test_same_instant_in_japan_and_utc(self):
        japan = timezone(timedelta(hours=9))
        self.assertEqual(
            build_access_claims(self.user, now=self.now, ttl_minutes=30),
            build_access_claims(self.user, now=self.now.astimezone(japan), ttl_minutes=30),
        )

    def test_invalid_lifetime(self):
        for minutes in [0, -10]:
            with self.subTest(minutes=minutes), self.assertRaises(ValueError):
                build_access_claims(self.user, now=self.now, ttl_minutes=minutes)

    def test_no_utc_offset(self):
        class UnknownOffset(tzinfo):
            def utcoffset(self, dt):
                return None

        for zone in [None, UnknownOffset()]:
            with self.subTest(zone=zone), self.assertRaises(ValueError):
                build_access_claims(self.user, now=self.now.replace(tzinfo=zone), ttl_minutes=30)

    def test_user_with_no_id(self):
        with self.assertRaises(ValueError):
            build_access_claims(User(), now=self.now, ttl_minutes=30)


class TokenTests(TestCase):
    def setUp(self):
        self.key = secrets.token_hex(32)
        self.enterContext(patch.dict(os.environ, SECRET_KEY=self.key))

    def test_expired_token_or_missing_claim_is_rejected(self):
        for payload in [
            {"sub": "example", "iat": 1, "exp": 100, "ver": 1},
            {"sub": "example", "iat": 1, "ver": 1},
            {"sub": "example", "iat": 1, "exp": 4_000_000_000},
            {"sub": "example", "iat": 1, "exp": 4_000_000_000, "ver": 0},
        ]:
            token = jwt.encode(payload, self.key, algorithm="HS256")
            with self.assertRaises(InvalidAccessTokenError):
                decode_access_token(token)

    def test_different_signing_key_is_rejected(self):
        token = create_access_token(User(id=UUID(int=1), token_version=1))
        with patch.dict(os.environ, SECRET_KEY=secrets.token_hex(32)):
            with self.assertRaises(InvalidAccessTokenError):
                decode_access_token(token)

    def test_no_default_signing_key(self):
        for key in ["", "short"]:
            with patch.dict(os.environ, SECRET_KEY=key), self.assertRaises(RuntimeError):
                create_access_token(User(id=UUID(int=1), token_version=1))
