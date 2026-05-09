from datetime import UTC, datetime, timedelta
import unittest

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import models  # noqa: F401
from app.api.v1.promo import redeem_promo
from app.api.v1.wallet import get_ledger
from app.core.config import settings
from app.db.base import Base
from app.models.user import User
from app.repositories.users import UserRepository
from app.schemas.promo import PromoRedeemRequest, PromoRedeemResponse
from app.services.auth import AuthService
from app.services.billing import BillingService
from app.services.promo import (
    PromoInactiveError,
    PromoService,
)


class PromoTestCase(unittest.TestCase):
    def setUp(self) -> None:
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(bind=engine)
        self.SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
        self.db = self.SessionLocal()

    def tearDown(self) -> None:
        self.db.close()

    def _register_user(self, email: str = "promo@example.com") -> User:
        AuthService(self.db).register(email=email, password="password123")
        user = UserRepository(self.db).get_by_email(email)
        self.assertIsNotNone(user)
        return user

    def test_user_redeems_promo_once_and_gets_credit(self) -> None:
        user = self._register_user()
        PromoService(self.db).upsert_promo(
            code="welcome500",
            credits=500,
            is_active=True,
            expires_at=datetime.now(UTC) + timedelta(days=1),
        )

        response = redeem_promo(
            PromoRedeemRequest(code=" welcome500 "),
            user,
            self.db,
        )

        self.assertIsInstance(response, PromoRedeemResponse)
        self.assertEqual(response.wallet.balance, settings.signup_bonus_credits + 500)
        self.assertEqual(response.ledger_entry.operation_type, "promo_bonus")
        self.assertEqual(response.ledger_entry.direction, "credit")
        self.assertEqual(response.promo.code, "WELCOME500")

        ledger = get_ledger(user, self.db)
        promo_entries = [
            entry for entry in ledger if entry.operation_type == "promo_bonus"
        ]
        self.assertEqual(len(promo_entries), 1)

        with self.assertRaises(HTTPException) as raised:
            redeem_promo(PromoRedeemRequest(code="WELCOME500"), user, self.db)
        self.assertEqual(raised.exception.status_code, 409)

        wallet = BillingService(self.db).get_or_create_wallet(user.id)
        self.assertEqual(wallet.balance, settings.signup_bonus_credits + 500)

    def test_inactive_seeded_promo_cannot_be_redeemed(self) -> None:
        user = self._register_user()
        PromoService(self.db).sync_seed_promos("DISABLED100:100:inactive:")

        with self.assertRaises(PromoInactiveError):
            PromoService(self.db).redeem(user_id=user.id, code="disabled100")


if __name__ == "__main__":
    unittest.main()
