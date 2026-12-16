import hashlib
import hmac
import secrets

from fastapi import Request, Response

from birdcam_web.config import settings

SESSION_COOKIE_NAME = "birdcam_session"
SESSION_MAX_AGE = 60 * 60 * 24 * 30  # 30 days


def _build_token(password: str) -> str:
    return hmac.new(
        settings.secret_key.encode("utf-8"),
        password.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def verify_password(password: str) -> bool:
    return secrets.compare_digest(password, settings.app_password)


def is_authenticated(request: Request) -> bool:
    cookie_token = request.cookies.get(SESSION_COOKIE_NAME)
    if not cookie_token:
        return False
    expected_token = _build_token(settings.app_password)
    return secrets.compare_digest(cookie_token, expected_token)


def set_session_cookie(response: Response) -> None:
    token = _build_token(settings.app_password)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=SESSION_MAX_AGE,
        httponly=True,
        samesite="lax",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(key=SESSION_COOKIE_NAME)
