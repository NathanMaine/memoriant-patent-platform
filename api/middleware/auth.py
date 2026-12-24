"""JWT authentication middleware for the patent platform API."""
from __future__ import annotations

import os

import jwt
import structlog
from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from api.schemas.errors import ErrorResponse

logger = structlog.get_logger(__name__)

# Paths that skip authentication entirely
_PUBLIC_PATHS: frozenset[str] = frozenset({"/health", "/docs", "/openapi.json"})


class AuthMiddleware(BaseHTTPMiddleware):
    """Decode a Supabase-compatible HS256 JWT and attach ``user_id`` to request state."""

    def _error(self, request: Request, message: str) -> JSONResponse:
        """Return a standardised 401 error response."""
        request_id = getattr(request.state, "request_id", None)
        return JSONResponse(
            status_code=401,
            content=ErrorResponse(
                error=message,
                code="AUTH_REQUIRED",
                request_id=request_id,
            ).model_dump(),
        )

    async def dispatch(self, request: Request, call_next):
        if request.url.path in _PUBLIC_PATHS:
            logger.debug("auth.skipped", path=request.url.path)
            return await call_next(request)

        auth_header: str | None = request.headers.get("Authorization")

        if not auth_header:
            logger.warning("auth.missing_header", path=request.url.path)
            return self._error(request, "Authorization header missing")

        parts = auth_header.split(" ", 1)
        if len(parts) != 2 or parts[0] != "Bearer":
            logger.warning("auth.bad_scheme", path=request.url.path, header=auth_header[:20])
            return self._error(request, "Authorization header must use Bearer scheme")

        token = parts[1].strip()
        if not token:
            logger.warning("auth.empty_token", path=request.url.path)
            return self._error(request, "Authorization header missing")

        secret = os.environ.get("JWT_SECRET", "")
        try:
            # Audience is checked below: it is optional, but Supabase user tokens set it.
            payload = jwt.decode(
                token, secret, algorithms=["HS256"], options={"verify_aud": False}
            )
        except jwt.ExpiredSignatureError:
            logger.warning("auth.token_expired", path=request.url.path)
            return self._error(request, "Token expired")
        except (jwt.InvalidTokenError, Exception):
            logger.warning("auth.invalid_token", path=request.url.path)
            return self._error(request, "Invalid token")

        # Supabase signs its public ``anon`` key and its ``service_role`` key with the
        # same secret. Neither identifies a user, so a subject is required.
        user_id = payload.get("sub")
        audience = payload.get("aud")
        audiences = audience if isinstance(audience, list) else [audience]
        if (
            not isinstance(user_id, str)
            or not user_id
            or payload.get("role") in ("anon", "service_role")
            or (audience is not None and "authenticated" not in audiences)
        ):
            logger.warning("auth.not_a_user_token", path=request.url.path)
            return self._error(request, "Invalid token")

        request.state.user_id = user_id
        logger.debug("auth.ok", path=request.url.path, user_id=user_id)
        return await call_next(request)
