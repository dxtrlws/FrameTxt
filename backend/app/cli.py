"""Command line for the container: `frametxt reset-password` (or `python -m app.cli reset-password`).

Run it with `docker exec -it frametxt frametxt reset-password` when the password is forgotten.
It sets a new password and signs out every browser.
"""

from __future__ import annotations

import argparse
import getpass
import sys

from . import auth, events
from .db import init_engine, run_migrations, session_scope


def reset_password(username: str | None, password: str | None) -> int:
    run_migrations()
    init_engine()
    with session_scope() as db:
        user = auth.find_user(db, username) if username else auth.owner(db)
        if user is None:
            print("There's no account yet: open FrameTxt in a browser to make one." if not username else f"No account called {username}.")
            return 1
        name = user.username
    if password is None:
        print(f"New password for {name} (at least {auth.MIN_PASSWORD} characters).")
        password = getpass.getpass("New password: ")
        if getpass.getpass("Password again: ") != password:
            print("The two passwords don't match. Nothing changed.")
            return 1
    problem = auth.password_problem(password, name)
    if problem:
        print(f"{problem} Nothing changed.")
        return 1
    with session_scope() as db:
        user = auth.find_user(db, name)
        user.password_hash = auth.hash_password(password)
        from .models import utcnow

        user.password_changed_at = utcnow()
        n = auth.end_other_sessions(db, user.id, None)
        events.log(db, "user", "password_reset", user.id, signed_out=n, by="command line")
    print(f"Password changed for {name}. Every browser has been signed out.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="frametxt", description="FrameTxt command line")
    sub = parser.add_subparsers(dest="command", required=True)
    reset = sub.add_parser("reset-password", help="Set a new password and sign out every browser")
    reset.add_argument("--username", help="The account (default: the owner)")
    reset.add_argument("--password-stdin", action="store_true", help="Read the new password from standard input")
    args = parser.parse_args(argv)
    if args.command == "reset-password":
        password = sys.stdin.readline().rstrip("\n") if args.password_stdin else None
        return reset_password(args.username, password)
    return 2


if __name__ == "__main__":
    sys.exit(main())
