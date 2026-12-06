# Sample Shop

A tiny web shop used as a fixture for EIH Project mode tests.

## How login works

`app/routes.py` receives the form and calls `login()` in `app/auth.py`, which loads the user
from `app/db.py` and checks the password hash.

## Run the tests

    python -m pytest tests
