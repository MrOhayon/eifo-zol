"""Device tokens and the ingest bearer token (docs/contracts.md section 5).

Device token format (no expiry for the MVP)::

    <user_id>.<issued_at>.<signature>

``user_id`` is the canonical UUID string, ``issued_at`` is Unix seconds, and ``signature`` is
unpadded base64url of HMAC-SHA256(JWT_SECRET, "<user_id>.<issued_at>"). Standard library only.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import time
import uuid
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.security.utils import get_authorization_scheme_param
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.db import get_session
from app.models.user import User

# auto_error=False: we raise our own 401 (HTTPBearer's own error is 403 in some versions).
_device_bearer = HTTPBearer(
    auto_error=False,
    scheme_name="DeviceToken",
    description="Token from POST /v1/auth/device",
)
_ingest_bearer = HTTPBearer(
    auto_error=False, scheme_name="IngestToken", description="INGEST_TOKEN"
)


class TokenError(ValueError):
    """The token is malformed, has a bad signature, or no secret is configured."""


def _secret() -> bytes:
    secret = settings.jwt_secret
    if not secret:
        raise TokenError("JWT_SECRET is not configured")
    return secret.encode("utf-8")


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding)


def _sign(payload: str) -> bytes:
    return hmac.new(_secret(), payload.encode("ascii"), hashlib.sha256).digest()


def issue_token(user_id: uuid.UUID | str, issued_at: int | None = None) -> str:
    """Return a signed device token for ``user_id``."""
    uid = user_id if isinstance(user_id, uuid.UUID) else uuid.UUID(str(user_id))
    ts = int(time.time()) if issued_at is None else int(issued_at)
    payload = f"{uid}.{ts}"
    return f"{payload}.{_b64url(_sign(payload))}"


def verify_token(token: str) -> uuid.UUID:
    """Return the user id inside a valid token, else raise ``TokenError``."""
    if not token or token.count(".") != 2:
        raise TokenError("malformed token")
    uid_text, ts_text, sig_text = token.split(".")
    try:
        uid = uuid.UUID(uid_text)
    except ValueError as exc:
        raise TokenError("malformed token") from exc
    if str(uid) != uid_text or not ts_text.isdigit() or not ts_text.isascii():
        raise TokenError("malformed token")
    try:
        signature = _b64url_decode(sig_text)
    except (binascii.Error, ValueError) as exc:
        raise TokenError("malformed token") from exc
    expected = _sign(f"{uid_text}.{ts_text}")
    if not hmac.compare_digest(signature, expected):
        raise TokenError("bad signature")
    return uid


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def current_user_id(
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(_device_bearer)
    ],
    session: Annotated[Session, Depends(get_session)],
) -> uuid.UUID:
    """FastAPI dependency: the authenticated user's id, or 401.

    The user must still exist, so a client holding a token from a wiped database gets 401 and
    re-registers through ``POST /v1/auth/device``.
    """
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized("missing bearer token")
    try:
        user_id = verify_token(credentials.credentials)
    except TokenError as exc:
        raise _unauthorized("invalid token") from exc
    exists = session.execute(
        select(User.id).where(User.id == user_id)
    ).scalar_one_or_none()
    if exists is None:
        raise _unauthorized("unknown user")
    return user_id


def ingest_token_error(authorization: str | None) -> str | None:
    """Why the ``Authorization`` header does not carry INGEST_TOKEN, or None when it does.

    Parses the header the way ``HTTPBearer`` does and compares in constant time. An empty
    or unset INGEST_TOKEN rejects every request. Shared by :func:`require_ingest_token`
    and the pre-body check in ``app.core.middleware`` (which runs before the multipart
    body is read).
    """
    scheme, token = get_authorization_scheme_param(authorization)
    if not (authorization and scheme and token) or scheme.lower() != "bearer":
        return "missing bearer token"
    expected = settings.ingest_token
    if not expected:
        return "ingest is disabled"
    if not hmac.compare_digest(token.encode("utf-8"), expected.encode("utf-8")):
        return "invalid ingest token"
    return None


def require_ingest_token(
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(_ingest_bearer)
    ],
) -> None:
    """FastAPI dependency for the ingest endpoint: constant-time check against INGEST_TOKEN.

    An empty or unset INGEST_TOKEN rejects every request. ``IngestPreAuthMiddleware``
    already rejected bad tokens before the body was read; this keeps the route safe on its
    own (and documents the security scheme in OpenAPI).
    """
    header = (
        None
        if credentials is None
        else f"{credentials.scheme} {credentials.credentials}"
    )
    error = ingest_token_error(header)
    if error is not None:
        raise _unauthorized(error)


CurrentUserId = Annotated[uuid.UUID, Depends(current_user_id)]
IngestAuth = Annotated[None, Depends(require_ingest_token)]
