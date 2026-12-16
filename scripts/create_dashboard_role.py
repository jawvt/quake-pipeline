"""Create (or re-key) a read-only Neon user for the hosted dashboard.

Run:  python scripts/create_dashboard_role.py

The dashboard runs on Streamlit Community Cloud, so the database address it holds
leaves this Mac. This gives it its own user that can only read quake_buffers:
every transaction is read-only and queries stop after 15 seconds.

Running it again sets a new random password (the old one stops working).
It writes the dashboard's address to .streamlit/secrets.toml (git-ignored), ready to
paste into the app's Secrets on Streamlit Community Cloud. The password is never printed.
"""

import os
import secrets
import sys
from pathlib import Path

import psycopg
from psycopg import sql
from sqlalchemy.engine import make_url

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.config import ROOT  # noqa: E402  (also loads .env)

ROLE = "dashboard_reader"
SECRETS = ROOT / ".streamlit" / "secrets.toml"


def main() -> int:
    admin_url = os.getenv("DATABASE_URL_UNPOOLED") or os.getenv("DATABASE_URL")
    app_url = os.getenv("DATABASE_URL") or admin_url  # the dashboard uses Neon's pooler
    if not admin_url:
        print("DATABASE_URL_UNPOOLED is not set; run `neon init` first (see README).")
        return 1
    password = secrets.token_urlsafe(32)
    role = sql.Identifier(ROLE)

    with psycopg.connect(admin_url, connect_timeout=20) as conn:
        db = conn.info.dbname
        exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", [ROLE]).fetchone()
        if not exists:
            conn.execute(sql.SQL("CREATE ROLE {} LOGIN").format(role))
        for stmt in [
            sql.SQL("ALTER ROLE {} WITH LOGIN PASSWORD {}").format(role, sql.Literal(password)),
            sql.SQL("ALTER ROLE {} SET default_transaction_read_only = on").format(role),
            sql.SQL("ALTER ROLE {} SET statement_timeout = '15s'").format(role),
            sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(db), role),
            sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(role),
            sql.SQL("GRANT SELECT ON quake_buffers TO {}").format(role),
        ]:
            conn.execute(stmt)
    print(f"{'Updated' if exists else 'Created'} read-only role {ROLE} on database {db}")

    url = make_url(app_url).set(drivername="postgresql", username=ROLE, password=password)
    SECRETS.parent.mkdir(exist_ok=True)
    SECRETS.write_text(
        "# Read-only database address for the dashboard. Git-ignored: never commit.\n"
        "# Paste this whole file into the app's Settings > Secrets on Streamlit Community Cloud.\n"
        f'DATABASE_URL = "{url.render_as_string(hide_password=False)}"\n'
    )
    SECRETS.chmod(0o600)
    print(f"Wrote {SECRETS.relative_to(ROOT)} (password not shown)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
