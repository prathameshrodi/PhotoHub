import sys, os
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from sqlmodel import Session, select
from app.db.session import engine
from app.models import User
from app.core.security import get_password_hash

def create_user(username, password, is_admin=False):
    with Session(engine) as session:
        existing = session.exec(select(User).where(User.username == username)).first()
        if existing:
            print(f"User '{username}' already exists.")
            return

        hashed = get_password_hash(password)
        user = User(username=username, hashed_password=hashed, is_admin=is_admin)
        session.add(user)
        session.commit()
        print(f"User '{username}' created successfully (Admin: {is_admin}).")

if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("Usage: python create_user.py <username> <password> [--admin]")
        print("Creating default admin/admin...")
        create_user("admin", "admin", is_admin=True)
    else:
        is_admin = "--admin" in sys.argv
        args = [arg for arg in sys.argv[1:] if arg != "--admin"]
        if len(args) < 2:
            print("Error: Username and password are required.")
            sys.exit(1)
        create_user(args[0], args[1], is_admin=is_admin)
