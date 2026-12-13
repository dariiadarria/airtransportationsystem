from datetime import datetime, timedelta, timezone
from hashlib import sha256
from secrets import token_urlsafe

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from aviapro.models import LoginSession, UserAccount

SESSION_COOKIE = "aviapro_session"
SESSION_LIFETIME = timedelta(hours=8)
PASSWORD_HASHER = PasswordHasher()
DUMMY_PASSWORD_HASH = PASSWORD_HASHER.hash(token_urlsafe())


def authenticate(db: Session, login: str, password: str) -> UserAccount | None:
    user = db.scalar(select(UserAccount).where(UserAccount.login == login.strip().casefold()))
    password_hash = user.password_hash if user else DUMMY_PASSWORD_HASH
    try:
        PASSWORD_HASHER.verify(password_hash, password)
    except (InvalidHashError, VerificationError):
        return None

    if user and PASSWORD_HASHER.check_needs_rehash(password_hash):
        user.password_hash = PASSWORD_HASHER.hash(password)
    return user


def session_token_hash(token: str) -> str:
    return sha256(token.encode("utf-8")).hexdigest()


def create_session(db: Session, user: UserAccount, previous_token: str | None) -> str:
    now = datetime.now(timezone.utc)
    db.execute(delete(LoginSession).where(LoginSession.expires_at <= now))
    if previous_token:
        end_session(db, previous_token)
    token = token_urlsafe(32)
    db.add(
        LoginSession(
            token_hash=session_token_hash(token),
            user_id=user.id,
            expires_at=now + SESSION_LIFETIME,
        )
    )
    return token


def end_session(db: Session, token: str) -> None:
    db.execute(delete(LoginSession).where(LoginSession.token_hash == session_token_hash(token)))


def session_user(db: Session, token: str) -> UserAccount | None:
    login_session = db.scalar(
        select(LoginSession).where(
            LoginSession.token_hash == session_token_hash(token),
            LoginSession.expires_at > datetime.now(timezone.utc),
        )
    )
    return login_session.user if login_session else None
