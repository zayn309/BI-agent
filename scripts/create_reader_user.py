"""Create (or update) the read-only Postgres user the agent connects as.

Uses DATABASE_URL (the owner) to set up the user named in AGENT_DATABASE_URL.
The user may only SELECT, also on tables the generator recreates later, and
every transaction it opens is read-only. Safe to run again.

    python scripts/create_reader_user.py
"""

from sqlalchemy import create_engine, make_url, text

from bi_agent import config


def main():
    reader = make_url(config.AGENT_DATABASE_URL)
    owner = make_url(config.DATABASE_URL)
    user, db = reader.username, reader.database
    owner_engine = create_engine(owner, isolation_level="AUTOCOMMIT")
    with owner_engine.connect() as c:
        q = c.dialect.identifier_preparer.quote
        exists = c.execute(text("SELECT 1 FROM pg_roles WHERE rolname = :u"), {"u": user}).scalar()
        verb = "ALTER" if exists else "CREATE"
        # A password can't be a bind parameter in CREATE ROLE; escape it as a literal.
        pw = reader.password.replace("'", "''")
        c.execute(text(f"{verb} ROLE {q(user)} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE "
                       f"PASSWORD '{pw}'"))
        c.execute(text(f"ALTER ROLE {q(user)} SET default_transaction_read_only = on"))
        c.execute(text(f"REVOKE ALL ON DATABASE {q(db)} FROM {q(user)}"))
        c.execute(text(f"GRANT CONNECT ON DATABASE {q(db)} TO {q(user)}"))
    owner_engine.dispose()

    # Table grants are per database, so connect to the agent's database.
    with create_engine(owner.set(database=db), isolation_level="AUTOCOMMIT").connect() as c:
        q = c.dialect.identifier_preparer.quote
        c.execute(text(f"REVOKE CREATE ON SCHEMA public FROM {q(user)}"))
        c.execute(text(f"GRANT USAGE ON SCHEMA public TO {q(user)}"))
        c.execute(text(f"GRANT SELECT ON ALL TABLES IN SCHEMA public TO {q(user)}"))
        # Tables the owner creates later (the generator drops and recreates them).
        c.execute(text(f"ALTER DEFAULT PRIVILEGES FOR ROLE {q(owner.username)} IN SCHEMA public "
                       f"GRANT SELECT ON TABLES TO {q(user)}"))
    print(f"{verb.lower()}d read-only user {user} on database {db}")


if __name__ == "__main__":
    main()
