"""Passwords, revocable local sessions and per-client throttling."""

import re
from dataclasses import dataclass
from datetime import timedelta
from hashlib import sha256
from secrets import token_urlsafe
from time import time

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import case, or_, select, update
from sqlalchemy.dialects.sqlite import insert

from app.db import HistoryDatabase
from app.models import AuditEvent, AuthSession, ConnectedSource, RateLimit, User, utcnow

SESSION_LIFETIME_SECONDS = 8 * 60 * 60
MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128
USER_NAME = re.compile(r"[a-z0-9][a-z0-9._-]{2,63}")
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}")
PASSWORDS = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)
DUMMY_PASSWORD_HASH = PASSWORDS.hash(token_urlsafe(32))


class AuthenticationError(RuntimeError):
    pass


class RateLimitExceeded(RuntimeError):
    def __init__(self, retry_after: int) -> None:
        self.retry_after = retry_after


@dataclass(frozen=True)
class Identity:
    user_id: str
    session_id: str


def fingerprint(secret: str) -> str:
    return sha256(secret.encode("utf-8")).hexdigest()


def consume_rate(
    db: HistoryDatabase, principal: str, *, limit: int, period: int
) -> None:
    now = int(time())
    window = now // period
    statement = insert(RateLimit).values(
        key=fingerprint(principal), window=window, hits=1
    )
    statement = statement.on_conflict_do_update(
        index_elements=[RateLimit.key],
        set_={
            "window": window,
            "hits": case((RateLimit.window < window, 1), else_=RateLimit.hits + 1),
        },
        where=or_(RateLimit.window < window, RateLimit.hits < limit),
    ).returning(RateLimit.hits)
    with db.sessions.begin() as session:
        if session.scalar(statement) is None:
            raise RateLimitExceeded(period - now % period)


def create_user(db: HistoryDatabase, username: str, password: str) -> str:
    username = username.strip().casefold()
    if not USER_NAME.fullmatch(username):
        raise ValueError(
            "Le nom local doit contenir 3 à 64 caractères parmi a–z, 0–9, point, tiret ou souligné."
        )
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        raise ValueError("Le mot de passe doit contenir entre 12 et 128 caractères.")
    user = User(username=username, password_hash=PASSWORDS.hash(password))
    with db.sessions.begin() as session:
        session.add(user)
        session.flush()
        session.add(
            ConnectedSource(
                user_id=user.id,
                kind="manual",
                account_ref="local",
                label_ciphertext=db.encrypt("Saisie locale"),
            )
        )
    return user.id


def new_session(user_id: str) -> tuple[str, AuthSession]:
    token = token_urlsafe(32)
    return token, AuthSession(
        user_id=user_id,
        token_hash=fingerprint(token),
        expires_at=utcnow() + timedelta(seconds=SESSION_LIFETIME_SECONDS),
    )


def login(
    db: HistoryDatabase,
    username: str,
    password: str,
    client: str,
    *,
    totp_code: str | None = None,
) -> str:
    clean_user = username.strip().casefold()
    consume_rate(db, f"login:{client}", limit=20, period=60)
    consume_rate(db, f"login-user:{clean_user}", limit=8, period=60)
    with db.sessions() as session:
        user = session.scalar(select(User).where(User.username == clean_user))
    password_hash = user.password_hash if user else DUMMY_PASSWORD_HASH
    try:
        PASSWORDS.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        raise AuthenticationError from None
    if user is None:
        raise AuthenticationError

    from app.security_hardening import verify_mfa_challenge

    if not verify_mfa_challenge(db, user.id, totp_code):
        with db.sessions.begin() as session:
            session.add(AuditEvent(user_id=user.id, action="session.mfa_failed"))
        raise AuthenticationError

    token, auth_session = new_session(user.id)
    with db.sessions.begin() as session:
        if PASSWORDS.check_needs_rehash(password_hash):
            session.execute(
                update(User)
                .where(User.id == user.id, User.password_hash == password_hash)
                .values(password_hash=PASSWORDS.hash(password))
            )
        session.add_all(
            [auth_session, AuditEvent(user_id=user.id, action="session.created")]
        )
    return token


def active_token(token: str):
    if not TOKEN_PATTERN.fullmatch(token):
        raise AuthenticationError
    return (
        AuthSession.token_hash == fingerprint(token),
        AuthSession.revoked_at.is_(None),
        AuthSession.expires_at > utcnow(),
    )


def authorize(db: HistoryDatabase, token: str) -> Identity:
    with db.sessions() as session:
        active = session.execute(
            select(AuthSession.user_id, AuthSession.id).where(*active_token(token))
        ).one_or_none()
    if active is None:
        raise AuthenticationError
    return Identity(*active)


def revoke(db: HistoryDatabase, token: str, *, rotate: bool = False) -> str | None:
    with db.sessions.begin() as session:
        user_id = session.scalar(
            update(AuthSession)
            .where(*active_token(token))
            .values(revoked_at=utcnow())
            .returning(AuthSession.user_id)
        )
        if user_id is None:
            raise AuthenticationError
        if rotate:
            replacement, auth_session = new_session(user_id)
            session.add_all(
                [auth_session, AuditEvent(user_id=user_id, action="session.rotated")]
            )
            return replacement
        session.add(AuditEvent(user_id=user_id, action="session.revoked"))
    return None
