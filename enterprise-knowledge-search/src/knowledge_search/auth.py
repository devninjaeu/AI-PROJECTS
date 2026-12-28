"""Who is asking, and which groups they belong to. Both come only from a signed token."""

from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from pydantic import BaseModel, ValidationError

from .config import Settings


class User(BaseModel):
    sub: str
    groups: list[str]


class InvalidToken(Exception):
    pass


class TokenVerifier:
    def __init__(self, settings: Settings):
        self._settings = settings
        self._jwks = jwt.PyJWKClient(settings.jwt_jwks_url) if settings.jwt_jwks_url else None

    def __call__(self, token: str) -> User:
        try:
            # The algorithm follows our configuration, never the token's own header.
            if self._jwks:
                key: Any = self._jwks.get_signing_key_from_jwt(token).key
                algorithms = ["RS256", "ES256"]
            else:
                key, algorithms = self._settings.jwt_secret.get_secret_value(), ["HS256"]
            claims = jwt.decode(
                token,
                key,
                algorithms=algorithms,
                audience=self._settings.jwt_audience,
                issuer=self._settings.jwt_issuer,
                options={"require": ["exp", "sub", "aud", "iss"]},
            )
            return User.model_validate(claims)
        except (jwt.PyJWTError, ValidationError) as exc:
            raise InvalidToken from exc


def demo_token(settings: Settings, user: str, groups: list[str], hours: int = 8) -> str:
    if not settings.jwt_secret:
        raise ValueError("Demo tokens need KS_JWT_SECRET")
    claims = {
        "sub": user,
        "groups": groups,
        "aud": settings.jwt_audience,
        "iss": settings.jwt_issuer,
        "exp": datetime.now(UTC) + timedelta(hours=hours),
    }
    return jwt.encode(claims, settings.jwt_secret.get_secret_value(), "HS256")
