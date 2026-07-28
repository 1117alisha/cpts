"""
Login-hardening tests: failed-attempt lockout, admin unlock / reset, counter
reset on success, and non-revealing error messages.

These use a dedicated throwaway account so they never lock out the shared demo
users that other tests depend on.
"""

import auth
from helpers import create_temp_user, user_row

LOCK_EMAIL = "locktest@cpts.ae"


def _bad_login(client, email, n=1):
    for _ in range(n):
        client.post("/login", data={"email": email, "password": "wrongpw"},
                    follow_redirects=True)


def test_account_locks_after_three_failed_attempts(client):
    create_temp_user(LOCK_EMAIL)
    _bad_login(client, LOCK_EMAIL, n=auth.MAX_FAILED_ATTEMPTS)
    row = user_row(LOCK_EMAIL)
    assert row["locked_at"] is not None, "account should be locked at the threshold"


def test_locked_account_rejects_even_correct_password(client):
    create_temp_user(LOCK_EMAIL)
    _bad_login(client, LOCK_EMAIL, n=auth.MAX_FAILED_ATTEMPTS)
    # Correct password now, but the account is locked.
    user, status = auth.authenticate(LOCK_EMAIL, "cpts123")
    assert status == "locked"
    assert user is None


def test_unlock_restores_access(client):
    create_temp_user(LOCK_EMAIL)
    _bad_login(client, LOCK_EMAIL, n=auth.MAX_FAILED_ATTEMPTS)
    assert auth.unlock_user(LOCK_EMAIL) is True
    user, status = auth.authenticate(LOCK_EMAIL, "cpts123")
    assert status == "ok"
    assert user["email"] == LOCK_EMAIL


def test_successful_login_resets_failed_counter(client):
    create_temp_user(LOCK_EMAIL)
    _bad_login(client, LOCK_EMAIL, n=auth.MAX_FAILED_ATTEMPTS - 1)  # just under the limit
    assert user_row(LOCK_EMAIL)["failed_login_attempts"] == auth.MAX_FAILED_ATTEMPTS - 1
    # A correct login should zero the counter.
    auth.authenticate(LOCK_EMAIL, "cpts123")
    assert user_row(LOCK_EMAIL)["failed_login_attempts"] == 0


def test_set_password_changes_credential_and_unlocks(client):
    create_temp_user(LOCK_EMAIL)
    _bad_login(client, LOCK_EMAIL, n=auth.MAX_FAILED_ATTEMPTS)  # lock it
    assert auth.set_user_password(LOCK_EMAIL, "newpass123") is True
    # Old password fails, new one works, account is unlocked.
    assert auth.authenticate(LOCK_EMAIL, "cpts123")[1] == "invalid"
    assert auth.authenticate(LOCK_EMAIL, "newpass123")[1] == "ok"


def test_unknown_email_gives_generic_invalid(client):
    user, status = auth.authenticate("nobody@cpts.ae", "whatever")
    assert user is None
    assert status == "invalid"   # not a distinct "no such user" — avoids enumeration
