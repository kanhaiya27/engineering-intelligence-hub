"""Password hashing and login."""

import hashlib

from app.config import SECRET_SALT, session_minutes
from app.db import get_user, save_user


def hash_password(password: str) -> str:
    return hashlib.sha256((SECRET_SALT + password).encode()).hexdigest()


def verify_password(password: str, password_hash: str) -> bool:
    return hash_password(password) == password_hash


def register(username: str, password: str) -> dict:
    return save_user(username, hash_password(password))


def login(username: str, password: str) -> dict:
    user = get_user(username)
    if not verify_password(password, user["password"]):
        raise PermissionError("wrong password")
    return {"user": username, "expires_in": session_minutes()}


class AuthService:
    """Object-style wrapper used by the routes."""

    def __init__(self, audit=None):
        self.audit = audit or []

    def login(self, username: str, password: str) -> dict:
        session = login(username, password)
        self.audit.append(username)
        return session
