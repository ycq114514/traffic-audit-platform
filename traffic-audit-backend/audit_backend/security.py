import hashlib
import hmac
import secrets
from datetime import timedelta

from fastapi import Request
from sqlalchemy import select

from .db import now
from .errors import APIError
from .models import LoginSession, Site, SiteMember, User

COOKIE = "traffic_audit_session"


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 600000).hex()
    return f"pbkdf2_sha256${salt}${digest}"


def check_password(password: str, encoded: str) -> bool:
    try:
        _, salt, expected = encoded.split("$")
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 600000).hex()
        return hmac.compare_digest(actual, expected)
    except ValueError:
        return False


def token_hash(token: str):
    return hashlib.sha256(token.encode()).hexdigest()


def bootstrap_admin(runtime):
    with runtime.db.session.begin() as session:
        if not session.scalar(select(User).where(User.username == runtime.settings.admin_username)):
            session.add(
                User(
                    username=runtime.settings.admin_username,
                    password_hash=hash_password(runtime.settings.admin_password),
                    is_admin=True,
                )
            )


def create_login(session, user, settings):
    token = secrets.token_urlsafe(48)
    login = LoginSession(
        user_id=user.id,
        token_hash=token_hash(token),
        csrf_token=secrets.token_urlsafe(32),
        expires_at=now() + timedelta(hours=settings.session_hours),
    )
    session.add(login)
    session.flush()
    return token, login


def authenticate(request: Request, session):
    token = request.cookies.get(COOKIE, "")
    login = session.scalar(
        select(LoginSession).where(
            LoginSession.token_hash == token_hash(token), LoginSession.expires_at > now()
        )
    )
    if not login:
        raise APIError(401, "AUTH_REQUIRED", "请先登录")
    user = session.get(User, login.user_id)
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        csrf = request.headers.get("X-CSRF-Token", "")
        if not hmac.compare_digest(csrf, login.csrf_token):
            raise APIError(403, "CSRF_REQUIRED", "请携带登录返回的 X-CSRF-Token")
    return user, login


def require_site(session, user, site_id):
    site = session.get(Site, site_id)
    member = session.get(SiteMember, {"site_id": site_id, "user_id": user.id})
    if not site or not member:
        raise APIError(404, "NOT_FOUND", "网站不存在或无访问权限")
    return site
