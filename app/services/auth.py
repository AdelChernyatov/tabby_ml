import logging

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import create_access_token, hash_password, verify_password
from app.repositories.users import UserRepository
from app.services.billing import BillingService, RelatedEntity

logger = logging.getLogger(__name__)


class AuthService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.users = UserRepository(db)

    def register(self, *, email: str, password: str) -> str:
        with self.db.begin():
            if self.users.get_by_email(email):
                raise ValueError("Email is already registered")

            user = self.users.create(
                email=email,
                password_hash=hash_password(password),
            )
            billing = BillingService(self.db)
            billing.get_or_create_wallet(user.id, commit=False)
            billing.credit(
                user.id,
                settings.signup_bonus_credits,
                "signup_bonus",
                RelatedEntity(entity_type="user", entity_id=str(user.id)),
                commit=False,
            )
            user_id = user.id

        logger.info("user registered", extra={"user_id": user_id})
        return create_access_token(subject=str(user_id))

    def login(self, *, email: str, password: str) -> str | None:
        user = self.users.get_by_email(email)
        if not user or not verify_password(password, user.password_hash):
            logger.info("user login failed")
            return None

        logger.info("user login succeeded", extra={"user_id": user.id})
        return create_access_token(subject=str(user.id))
