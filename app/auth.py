"""
Authentication helpers — password hashing, login, and session checks.
Uses bcrypt for password hashing (matches Phase 3 design).
"""

import os
import bcrypt
from functools import wraps
from flask import session, redirect, url_for, flash, request

import db

# Number of consecutive failed attempts before an account is locked.
# Defaults to 3 (the Phase 3 requirement); override with LOGIN_MAX_ATTEMPTS.
MAX_FAILED_ATTEMPTS = int(os.environ.get("LOGIN_MAX_ATTEMPTS", "3"))


def hash_password(plaintext):
    """Hash a plaintext password using bcrypt."""
    return bcrypt.hashpw(plaintext.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plaintext, hashed):
    """Check if a plaintext password matches the stored bcrypt hash."""
    try:
        return bcrypt.checkpw(plaintext.encode("utf-8"), hashed.encode("utf-8"))
    except (ValueError, AttributeError):
        return False


def authenticate(email, password):
    """
    Look up a user by email and verify their password, enforcing account lockout.

    Returns a (user, status) tuple:
      * ("ok")      -> user dict (password stripped); failed counter reset.
      * ("invalid") -> user is None; email/password wrong (or unknown/inactive).
      * ("locked")  -> user is None; account is locked (already, or just now).

    The "invalid" message is intentionally identical for unknown email and wrong
    password, so the form never reveals whether an email is registered.
    """
    user = db.query(
        """
        SELECT u.UserID, u.first_name, u.last_name, u.email, u.Password,
               u.IsActive, u.failed_login_attempts, u.locked_at,
               r.RoleID, r.role_name, r.department
        FROM User u
        JOIN Role r ON r.RoleID = u.RoleID
        WHERE u.email = %s
        """,
        (email,),
        fetch_one=True,
    )

    # Unknown or deactivated account: generic failure, no attempt tracking.
    if not user or not user["IsActive"]:
        return None, "invalid"

    # Already locked: reject before even checking the password.
    if user["locked_at"] is not None:
        return None, "locked"

    if verify_password(password, user["Password"]):
        # Success: clear the failed counter and stamp the login time.
        db.execute(
            "UPDATE User SET failed_login_attempts = 0, last_login_at = NOW() "
            "WHERE UserID = %s",
            (user["UserID"],),
        )
        del user["Password"]
        return user, "ok"

    # Wrong password: increment the counter and lock if the threshold is reached.
    attempts = user["failed_login_attempts"] + 1
    if attempts >= MAX_FAILED_ATTEMPTS:
        db.execute(
            "UPDATE User SET failed_login_attempts = %s, locked_at = NOW() "
            "WHERE UserID = %s",
            (attempts, user["UserID"]),
        )
        return None, "locked"

    db.execute(
        "UPDATE User SET failed_login_attempts = %s WHERE UserID = %s",
        (attempts, user["UserID"]),
    )
    return None, "invalid"


# --- Admin helpers (used by manage.py; the report's lockout model is "contact
#     the admin", so unlocking and resetting are administrative actions) -------

def unlock_user(email):
    """Clear a lockout and reset the failed counter. Returns True if a user matched."""
    rows = db.query("SELECT UserID FROM User WHERE email = %s", (email,), fetch_one=True)
    if not rows:
        return False
    db.execute(
        "UPDATE User SET locked_at = NULL, failed_login_attempts = 0 WHERE email = %s",
        (email,),
    )
    return True


def set_user_password(email, new_password):
    """Set a new password (also unlocks the account). Returns True if a user matched."""
    rows = db.query("SELECT UserID FROM User WHERE email = %s", (email,), fetch_one=True)
    if not rows:
        return False
    db.execute(
        "UPDATE User SET Password = %s, locked_at = NULL, failed_login_attempts = 0 "
        "WHERE email = %s",
        (hash_password(new_password), email),
    )
    return True


def list_locked_users():
    """Return all currently locked accounts."""
    return db.query(
        "SELECT email, failed_login_attempts, locked_at FROM User "
        "WHERE locked_at IS NOT NULL ORDER BY locked_at"
    )


def login_user(user):
    """Save user info into the session after successful authentication."""
    session["user_id"] = user["UserID"]
    session["user_name"] = f"{user['first_name']} {user['last_name']}"
    session["role_name"] = user["role_name"]
    session["department"] = user["department"]


def logout_user():
    """Clear the session."""
    session.clear()


def current_user():
    """Return the dict of session info for the logged-in user, or None."""
    if "user_id" not in session:
        return None
    return {
        "user_id": session["user_id"],
        "user_name": session["user_name"],
        "role_name": session["role_name"],
        "department": session["department"],
    }


def login_required(view_func):
    """Decorator: redirect to login if no user is authenticated."""
    @wraps(view_func)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to continue.", "warning")
            return redirect(url_for("login", next=request.path))
        return view_func(*args, **kwargs)
    return wrapper


def role_required(*allowed_roles):
    """
    Decorator: only allow users whose role is in the allowed list.
    Use as @role_required('Project Manager', 'Procurement Manager')
    """
    def decorator(view_func):
        @wraps(view_func)
        def wrapper(*args, **kwargs):
            if "user_id" not in session:
                flash("Please log in to continue.", "warning")
                return redirect(url_for("login"))
            if session.get("role_name") not in allowed_roles:
                flash("You do not have permission to access that page.", "danger")
                return redirect(url_for("dashboard"))
            return view_func(*args, **kwargs)
        return wrapper
    return decorator
