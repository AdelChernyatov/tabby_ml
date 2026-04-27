from sqlalchemy.orm import Session

from app.core.security import create_access_token, hash_password, verify_password
from app.models.user import User
from app.repositories.users import UserRepository


class AuthService:
    def __init__(self, db: Session) -> None:
        self.users = UserRepository(db)

    def register(self, *, email: str, password: str) -> User:
        if self.users.get_by_email(email):
            raise ValueError("Email is already registered")

        return self.users.create(
            email=email,
            password_hash=hash_password(password),
        )

    def login(self, *, email: str, password: str) -> str | None:
        user = self.users.get_by_email(email)
        if not user or not verify_password(password, user.password_hash):
            return None

        return create_access_token(subject=str(user.id))
