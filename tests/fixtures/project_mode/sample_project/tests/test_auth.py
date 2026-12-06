from app.auth import login, register


def test_login_after_register():
    register("ann", "pw")
    assert login("ann", "pw")["user"] == "ann"
