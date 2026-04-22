import argparse
from getpass import getpass

from sqlalchemy import create_engine, text
from werkzeug.security import generate_password_hash

from config import Config


def main():
    parser = argparse.ArgumentParser(description="Add an admin to MySQL with hashed password.")
    parser.add_argument("--admin-id", type=int, required=True, help="admin_id (int)")
    parser.add_argument("--admin-name", required=True, help="admin_name (varchar)")
    parser.add_argument("--admin-email", required=True, help="admin_email (varchar, unique)")
    parser.add_argument(
        "--admin-password",
        default=None,
        help="Plain password. If omitted, you will be prompted securely.",
    )
    parser.add_argument("--role", default="moderator", choices=["super", "moderator"], help="Default: moderator")
    parser.add_argument("--status", default="active", choices=["active", "banned"], help="Default: active")
    parser.add_argument("--table", default="admin", help="Admin table name in MySQL (default: admin)")
    args = parser.parse_args()

    password_text = args.admin_password
    if not password_text:
        password_text = getpass("Admin password (input hidden): ").strip()
    if not password_text:
        raise SystemExit("Password cannot be empty.")

    hashed_password = generate_password_hash(password_text)

    engine = create_engine(Config.SQLALCHEMY_DATABASE_URI)
    insert_sql = text(
        f"""
        INSERT INTO {args.table}
            (admin_id, admin_name, admin_email, admin_password, role, status)
        VALUES
            (:admin_id, :admin_name, :admin_email, :admin_password, :role, :status)
        """
    )

    params = {
        "admin_id": args.admin_id,
        "admin_name": args.admin_name,
        "admin_email": args.admin_email,
        "admin_password": hashed_password,
        "role": args.role,
        "status": args.status,
    }

    try:
        with engine.begin() as conn:
            conn.execute(insert_sql, params)
        print("Admin added successfully.")
        print(f"Email: {args.admin_email}")
        print("Password has been stored as HASH (not plaintext).")
    except Exception as e:
        print(f"Failed to add admin: {e}")
        raise SystemExit(1)


if __name__ == "__main__":
    main()

