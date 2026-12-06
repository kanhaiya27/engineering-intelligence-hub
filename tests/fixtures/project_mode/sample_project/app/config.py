"""Settings for the sample shop."""

SECRET_SALT = "fixture-salt"
SESSION_MINUTES = 30


def session_minutes() -> int:
    return SESSION_MINUTES
