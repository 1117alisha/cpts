"""
First-run administrator registration.

The app ships with no user accounts. On a fresh database the FIRST account is
created through a one-time /setup page, as a Procurement Manager (the role that
owns user management and master data). Once any user exists, /setup closes
permanently and all further users are created by an admin through the Master
Data -> Users screen.

This avoids shipping shared demo credentials in the repo while still giving a
safe, self-service way to bootstrap a real deployment.
"""

import re

import db
import auth

ADMIN_ROLE = "Procurement Manager"
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def setup_complete():
    """True once at least one user exists (so /setup must refuse)."""
    row = db.query("SELECT COUNT(*) AS n FROM User", fetch_one=True)
    return (row["n"] if row else 0) > 0


def create_admin(first_name, last_name, email, password):
    """
    Create the first administrator (Procurement Manager). Returns (ok, error).
    Caller is responsible for the 'only when empty' guard.
    """
    first_name = (first_name or "").strip()
    last_name = (last_name or "").strip()
    email = (email or "").strip()

    if not first_name or not last_name or not email or not password:
        return False, "All fields are required."
    if not EMAIL_RE.match(email):
        return False, "Please enter a valid email address."
    if len(password) < 8:
        return False, "Password must be at least 8 characters."

    role = db.query("SELECT RoleID FROM Role WHERE role_name = %s", (ADMIN_ROLE,),
                    fetch_one=True)
    if not role:
        return False, "Role data is missing; cannot create the administrator."

    try:
        db.execute(
            "INSERT INTO User (first_name, last_name, RoleID, email, Password) "
            "VALUES (%s, %s, %s, %s, %s)",
            (first_name, last_name, role["RoleID"], email, auth.hash_password(password)),
        )
    except Exception as e:
        return False, f"Could not create the administrator (is the email already used?): {e}"
    return True, None
