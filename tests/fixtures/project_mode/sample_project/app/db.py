"""In-memory user store."""

from typing import Dict, Optional

_USERS: Dict[str, dict] = {}


def save_user(username: str, password_hash: str) -> dict:
    user = {"username": username, "password": password_hash}
    _USERS[username] = user
    return user


def get_user(username: str) -> Optional[dict]:
    """The user, or None when nobody has this name."""
    return _USERS.get(username)
