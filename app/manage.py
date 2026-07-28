#!/usr/bin/env python3
"""
Small administrative CLI for account management.

The login lockout model is "after too many failed attempts, contact the admin",
so unlocking and password resets are deliberately admin actions rather than a
self-service email flow (the system has no email infrastructure).

Usage (with the DB_* env vars pointing at the database):
    python manage.py list-locked
    python manage.py unlock <email>
    python manage.py set-password <email> <new_password>

Inside Docker:
    docker compose exec web python manage.py unlock someone@cpts.ae
"""

import sys

import auth


def _usage_and_exit():
    print(__doc__.strip())
    sys.exit(1)


def main(argv):
    if not argv:
        _usage_and_exit()

    command = argv[0]

    if command == "list-locked":
        locked = auth.list_locked_users()
        if not locked:
            print("No locked accounts.")
            return
        print(f"{'EMAIL':<35} {'ATTEMPTS':<9} LOCKED AT")
        for row in locked:
            print(f"{row['email']:<35} {row['failed_login_attempts']:<9} {row['locked_at']}")

    elif command == "unlock":
        if len(argv) != 2:
            _usage_and_exit()
        email = argv[1]
        if auth.unlock_user(email):
            print(f"Unlocked: {email}")
        else:
            print(f"No such user: {email}")
            sys.exit(1)

    elif command == "set-password":
        if len(argv) != 3:
            _usage_and_exit()
        email, new_password = argv[1], argv[2]
        if auth.set_user_password(email, new_password):
            print(f"Password updated (and account unlocked): {email}")
        else:
            print(f"No such user: {email}")
            sys.exit(1)

    else:
        _usage_and_exit()


if __name__ == "__main__":
    main(sys.argv[1:])
