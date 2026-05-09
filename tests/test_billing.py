import unittest

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import models  # noqa: F401
from app.api.v1.auth import register as register_route
from app.api.v1.wallet import get_ledger, get_wallet, topup
from app.core.config import settings
from app.db.base import Base
from app.models.user import User
from app.repositories.users import UserRepository
from app.schemas.auth import RegisterRequest, TokenResponse
from app.schemas.wallet import TopupRequest, TopupResponse
from app.services.auth import AuthService
from app.services.billing import (
    BillingService,
    InsufficientBalanceError,
    RelatedEntity,
    calculate_feasibility_probe_price,
    calculate_training_price,
)


class BillingTestCase(unittest.TestCase):
    def setUp(self) -> None:
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(bind=engine)
        self.SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
        self.db = self.SessionLocal()

    def tearDown(self) -> None:
        self.db.close()

    def _register_user(self, email: str = "user@example.com") -> User:
        AuthService(self.db).register(email=email, password="password123")
        user = UserRepository(self.db).get_by_email(email)
        self.assertIsNotNone(user)
        return user

    def test_register_returns_token_and_creates_signup_bonus(self) -> None:
        response = register_route(
            RegisterRequest(email="new@example.com", password="password123"),
            self.db,
        )

        self.assertIsInstance(response, TokenResponse)
        self.assertEqual(response.token_type, "bearer")
        self.assertTrue(response.access_token)

        user = UserRepository(self.db).get_by_email("new@example.com")
        self.assertIsNotNone(user)

        wallet = get_wallet(user, self.db)
        self.assertEqual(wallet.balance, settings.signup_bonus_credits)

        ledger = get_ledger(user, self.db)
        self.assertEqual(len(ledger), 1)
        self.assertEqual(ledger[0].operation_type, "signup_bonus")
        self.assertEqual(ledger[0].direction, "credit")

    def test_test_topup_is_idempotent(self) -> None:
        user = self._register_user()

        first = topup(
            TopupRequest(amount=500, idempotency_key="topup-1"),
            user,
            self.db,
        )
        second = topup(
            TopupRequest(amount=500, idempotency_key="topup-1"),
            user,
            self.db,
        )

        self.assertIsInstance(first, TopupResponse)
        self.assertEqual(first.wallet.balance, settings.signup_bonus_credits + 500)
        self.assertEqual(second.wallet.balance, settings.signup_bonus_credits + 500)
        self.assertEqual(first.ledger_entry.id, second.ledger_entry.id)

        ledger = get_ledger(user, self.db)
        self.assertEqual(len(ledger), 2)

    def test_charge_updates_ledger_and_does_not_overdraw(self) -> None:
        user = self._register_user()
        billing = BillingService(self.db)

        entry = billing.charge(
            user.id,
            200,
            "training_charge",
            RelatedEntity(entity_type="training_job", entity_id="job-1"),
        )
        wallet = billing.get_or_create_wallet(user.id)

        self.assertEqual(entry.direction, "debit")
        self.assertEqual(wallet.balance, settings.signup_bonus_credits - 200)
        self.assertTrue(
            billing.check_balance(user.id, settings.signup_bonus_credits - 200)
        )

        with self.assertRaises(InsufficientBalanceError):
            billing.charge(
                user.id,
                settings.signup_bonus_credits * 10,
                "training_charge",
                RelatedEntity(entity_type="training_job", entity_id="job-2"),
            )

        wallet = billing.get_or_create_wallet(user.id)
        ledger = billing.list_ledger(user.id)
        debit_entries = [item for item in ledger if item.direction == "debit"]

        self.assertEqual(wallet.balance, settings.signup_bonus_credits - 200)
        self.assertEqual(len(debit_entries), 1)

    def test_training_price_scales_by_model_rows_and_columns(self) -> None:
        self.assertEqual(
            calculate_training_price(
                task_type="classification",
                model_type="logreg",
                row_count=100,
                column_count=10,
            ),
            10,
        )
        self.assertEqual(
            calculate_training_price(
                task_type="regression",
                model_type="linreg",
                row_count=100,
                column_count=10,
            ),
            10,
        )
        self.assertEqual(
            calculate_training_price(
                task_type="classification",
                model_type="randomforest",
                row_count=100,
                column_count=20,
            ),
            60,
        )
        self.assertEqual(
            calculate_training_price(
                task_type="regression",
                model_type="catboost",
                row_count=50,
                column_count=5,
            ),
            15,
        )

    def test_training_price_has_minimum_one_credit(self) -> None:
        self.assertEqual(
            calculate_training_price(
                task_type="classification",
                model_type="logreg",
                row_count=1,
                column_count=1,
            ),
            1,
        )

    def test_feasibility_probe_price_is_minimal_credit(self) -> None:
        self.assertEqual(calculate_feasibility_probe_price(), 1)


if __name__ == "__main__":
    unittest.main()
