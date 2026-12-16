"""Create and manage administrators from a command line. There is no default administrator.

    python -m backend.admin_cli create-admin --email you@uni.edu [--name N] [--password-stdin]
    python -m backend.admin_cli reset-totp --email you@uni.edu
    python -m backend.admin_cli demote --email you@uni.edu
    python -m backend.admin_cli list-admins
    python -m backend.admin_cli setup-free-models    # Google AI Studio and Groq free tiers

It also works from the owner's computer against a hosted database: set DATABASE_URL and the
same CASEWRIGHT_SECRET as the server (it encrypts the two-factor secrets).
"""
import argparse
import getpass
import os
import re
import sys
import time

from .accounts import auth, totp
from .ai_services import provider_store
from . import config
from .core import crypto, db, settings
from .web import security

ACTOR = {"email": "command line"}


class CliError(Exception):
    pass


def _check_environment(secret_changed: bool) -> None:
    if config.DATABASE_URL and (config.SECRET in config.PUBLIC_SECRETS or len(config.SECRET) < config.MIN_SECRET_LENGTH):
        raise CliError(f"DATABASE_URL is set, so CASEWRIGHT_SECRET must be the server's own secret (at least "
                       f"{config.MIN_SECRET_LENGTH} characters, not a published value).")
    config.check_secret()
    db.init()
    if not secret_changed and not _secret_matches():
        raise CliError("CASEWRIGHT_SECRET does not match the one that encrypted the data in this database. Use the "
                       "server's secret. If you changed it on purpose, add --secret-changed.")


def _secret_matches() -> bool:
    """False only if the database holds encrypted values and none can be read with this secret."""
    stored = [(r["totp_secret"], f"totp:{r['id']}")
              for r in db.q("SELECT id, totp_secret FROM users WHERE totp_secret IS NOT NULL")]
    stored += [(r["api_key_enc"], f"provider:{r['id']}:{r['base_url']}")
               for r in db.q("SELECT id, base_url, api_key_enc FROM ai_providers WHERE api_key_enc IS NOT NULL")]
    for token, context in stored:
        try:
            crypto.decrypt(token, context)
            return True
        except crypto.SecretError:
            pass
    return not stored


def _user(email: str) -> dict | None:
    return db.q1("SELECT * FROM users WHERE email=?", (email,))


def _new_password(from_stdin: bool, email: str) -> str:
    if from_stdin:
        password = sys.stdin.readline().rstrip("\r\n")
    else:
        password = getpass.getpass("Password for the administrator: ")
        if getpass.getpass("Repeat it: ") != password:
            raise CliError("The two passwords are not the same.")
    try:
        auth.validate_password(password, email)
    except ValueError as e:
        raise CliError(str(e))
    return password


def _set_totp(user_id: str) -> str:
    secret = totp.new_secret()
    db.ex("UPDATE users SET totp_secret=?, totp_last_step=0 WHERE id=?",
          (crypto.encrypt(secret, f"totp:{user_id}"), user_id))
    return secret


def _show_totp(secret: str, email: str) -> None:
    print("\nAdd this to an authenticator app now. It is not shown again.")
    print(f"  Secret key: {secret}")
    print(f"  Address:    {totp.uri(secret, email)}")


def create_admin(args) -> None:
    email = auth.normalise_email(args.email)
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        raise CliError("Please give a valid email address.")
    existing = _user(email)
    # Always a new password, also for an existing account: someone else may have registered this address.
    password = _new_password(args.password_stdin, email)
    name = (args.name or "").strip()[:120]
    with db.tx():
        if existing:
            uid = existing["id"]
            db.ex("UPDATE users SET role='admin', disabled=0, name=? WHERE id=?", (name or existing["name"], uid))
            auth.set_password(uid, password)  # also ends every session
        else:
            uid = db.new_id()
            db.ex("INSERT INTO users (id,email,name,password_hash,created_at,role) VALUES (?,?,?,?,?,'admin')",
                  (uid, email, name or "Administrator", auth.hash_password(password), db.now()))
        secret = _set_totp(uid)
        security.audit("admin.cli.create_admin", actor=ACTOR, target=email, detail={"existing_account": bool(existing)})
    where = "the PostgreSQL database in DATABASE_URL" if db.backend() == "postgres" else f"SQLite file {config.DB_PATH}"
    print(f"{email} is now an administrator in {where}.")
    if existing:
        print("The account already existed. Its password has been replaced and it was signed out everywhere.")
    _show_totp(secret, email)


def reset_totp(args) -> None:
    u = _user(args.email)
    if not u or u["role"] != "admin":
        raise CliError("There is no administrator with that email address.")
    with db.tx():
        secret = _set_totp(u["id"])
        auth.end_all_sessions(u["id"])
        security.audit("admin.cli.reset_totp", actor=ACTOR, target=u["email"])
    print(f"New two-factor secret for {u['email']}. The old one no longer works.")
    _show_totp(secret, u["email"])


def demote(args) -> None:
    u = _user(args.email)
    if not u or u["role"] != "admin":
        raise CliError("There is no administrator with that email address.")
    with db.tx():
        db.ex("UPDATE users SET role='user', totp_secret=NULL, totp_last_step=0 WHERE id=?", (u["id"],))
        auth.end_all_sessions(u["id"])
        security.audit("admin.cli.demote", actor=ACTOR, target=u["email"])
    print(f"{u['email']} is no longer an administrator.")
    if not db.q1("SELECT 1 AS x FROM users WHERE role='admin' AND disabled=0"):
        print("Warning: there is now no administrator.")


def list_admins(args) -> None:
    rows = db.q("SELECT email,name,disabled,totp_secret,last_login_at FROM users WHERE role='admin' ORDER BY email")
    if not rows:
        print("There is no administrator yet.")
    for r in rows:
        last = time.strftime("%Y-%m-%d %H:%M", time.localtime(r["last_login_at"])) if r["last_login_at"] else "never"
        print(f"{r['email']}  {r['name']}  two-factor: {'yes' if r['totp_secret'] else 'NO'}  "
              f"{'DISABLED  ' if r['disabled'] else ''}last sign-in: {last}")


# Best model first. Jobs that need many cheap calls start with the models that allow 500 a day.
WRITING = ["gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.6-flash", "gemini-3-flash-preview",
           "gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]
LITE = WRITING[-2:]
SCREENING = ["openai/gpt-oss-20b", "openai/gpt-oss-120b", *LITE]
HIGH_VOLUME_JOBS = ("reading", "checking", "arena")


def setup_free_models(args) -> None:
    """One provider entry per free model, and the order they are tried in. Safe to run again."""
    keys = {kind: os.getenv(env) or getpass.getpass(f"{label} API key (not shown): ").strip()
            for kind, env, label in (("gemini", "GEMINI_API_KEY", "Google AI Studio"), ("groq", "GROQ_API_KEY", "Groq"))}
    if not all(keys.values()):
        raise CliError("Both keys are needed.")
    have = {(p["kind"], p["model_writing"]): p["id"] for p in provider_store.list_providers()}
    ids = {}
    for model in dict.fromkeys(WRITING + SCREENING):
        kind = "groq" if "/" in model else "gemini"
        data = {"name": model.split("/")[-1], "model_writing": model, "api_key": keys[kind], "enabled": True}
        try:
            old = have.get((kind, model))
            ids[model] = (provider_store.update_provider(old, data) if old
                          else provider_store.create_provider({**data, "kind": kind}))["id"]
        except ValueError as e:
            raise CliError(str(e))
    provider_store.set_order("writing", [ids[m] for m in WRITING])
    provider_store.set_order("screening", [ids[m] for m in SCREENING])
    for job in settings.JOBS:
        provider_store.set_order(job, [ids[m] for m in LITE] if job in HIGH_VOLUME_JOBS else [])
    security.audit("admin.cli.setup_free_models", actor=ACTOR)
    print(f"Set up {len(ids)} free models. Any other provider is kept but no longer used.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m backend.admin_cli", description="Manage Casewright administrators.")
    sub = parser.add_subparsers(dest="command", required=True)
    for command, fn in (("create-admin", create_admin), ("reset-totp", reset_totp), ("demote", demote),
                        ("list-admins", list_admins), ("setup-free-models", setup_free_models)):
        p = sub.add_parser(command)
        p.set_defaults(fn=fn)
        p.add_argument("--secret-changed", action="store_true",
                       help="continue although CASEWRIGHT_SECRET cannot read the stored values")
        if command not in ("list-admins", "setup-free-models"):
            p.add_argument("--email", required=True, type=lambda s: s.strip().lower())
        if command == "create-admin":
            p.add_argument("--name", default="")
            p.add_argument("--password-stdin", action="store_true", help="read the password from standard input")
    args = parser.parse_args(argv)
    try:
        _check_environment(args.secret_changed)
        args.fn(args)
    except (CliError, config.ConfigError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    try:
        code = main()
    finally:
        db.reset_connection()
    sys.exit(code)
