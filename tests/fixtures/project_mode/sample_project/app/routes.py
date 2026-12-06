"""HTTP-like handlers (framework-free so the fixture has no dependencies)."""

from .auth import AuthService, register
from . import db

service = AuthService()


def handle_login(form: dict) -> dict:
    try:
        return {"status": 200, "body": service.login(form["username"], form["password"])}
    except PermissionError as exc:
        return {"status": 401, "body": str(exc)}


def handle_register(form: dict) -> dict:
    if db.get_user(form["username"]):
        return {"status": 409, "body": "exists"}
    return {"status": 201, "body": register(form["username"], form["password"])}
