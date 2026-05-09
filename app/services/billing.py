import logging
import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import TypeVar

from sqlalchemy.orm import Session

from app.models.ledger_entry import LedgerEntry
from app.models.wallet import Wallet
from app.repositories.ledger import LedgerRepository
from app.repositories.wallets import WalletRepository

T = TypeVar("T")
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RelatedEntity:
    entity_type: str
    entity_id: str


class BillingError(ValueError):
    pass


class InsufficientBalanceError(BillingError):
    pass


TRAINING_BASE_PRICES = {
    ("regression", "linreg"): 10,
    ("regression", "randomforest"): 30,
    ("regression", "catboost"): 60,
    ("classification", "logreg"): 10,
    ("classification", "randomforest"): 30,
    ("classification", "catboost"): 60,
}
FEASIBILITY_PROBE_PRICE = 1
MODEL_EXPORT_PRICE = 50
SINGLE_INFERENCE_PRICE = 1
BATCH_INFERENCE_BASE_PRICE = 10
BATCH_INFERENCE_PRICE_PER_100_ROWS = 5


def calculate_feasibility_probe_price() -> int:
    return FEASIBILITY_PROBE_PRICE


def calculate_model_export_price() -> int:
    return MODEL_EXPORT_PRICE


def calculate_single_inference_price() -> int:
    return SINGLE_INFERENCE_PRICE


def calculate_batch_inference_price(row_count: int) -> int:
    billable_rows = max(row_count, 1)
    row_units = math.ceil(billable_rows / 100)
    return BATCH_INFERENCE_BASE_PRICE + row_units * BATCH_INFERENCE_PRICE_PER_100_ROWS


def calculate_training_price(
    *,
    task_type: str,
    model_type: str,
    row_count: int,
    column_count: int,
) -> int:
    try:
        base_price = TRAINING_BASE_PRICES[(task_type, model_type)]
    except KeyError as exc:
        raise BillingError(
            f"Unsupported training model: {task_type}/{model_type}"
        ) from exc

    billable_rows = max(row_count, 1)
    billable_columns = max(column_count, 1)
    price = base_price * (billable_rows / 100) * (billable_columns / 10)
    return max(math.ceil(price), 1)


class BillingService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.wallets = WalletRepository(db)
        self.ledger = LedgerRepository(db)

    def get_or_create_wallet(self, user_id: int, *, commit: bool = True) -> Wallet:
        def operation() -> Wallet:
            wallet = self.wallets.get_by_user_id(user_id)
            if wallet:
                return wallet
            return self.wallets.create(user_id=user_id)

        return self._run(operation, commit=commit)

    def credit(
        self,
        user_id: int,
        amount: int,
        operation_type: str,
        related_entity: RelatedEntity,
        *,
        commit: bool = True,
    ) -> LedgerEntry:
        entry = self._apply(
            user_id=user_id,
            amount=amount,
            direction="credit",
            operation_type=operation_type,
            related_entity=related_entity,
            commit=commit,
        )
        self._log_entry("wallet credited", entry)
        return entry

    def charge(
        self,
        user_id: int,
        amount: int,
        operation_type: str,
        related_entity: RelatedEntity,
        *,
        commit: bool = True,
    ) -> LedgerEntry:
        entry = self._apply(
            user_id=user_id,
            amount=amount,
            direction="debit",
            operation_type=operation_type,
            related_entity=related_entity,
            commit=commit,
        )
        self._log_entry("wallet charged", entry)
        return entry

    def check_balance(self, user_id: int, amount: int) -> bool:
        self._validate_amount(amount)
        wallet = self.wallets.get_by_user_id(user_id)
        return bool(wallet and wallet.balance >= amount)

    def get_operation(
        self,
        *,
        user_id: int,
        operation_type: str,
        related_entity: RelatedEntity,
    ) -> LedgerEntry | None:
        return self.ledger.get_operation(
            user_id=user_id,
            operation_type=operation_type,
            related_entity_type=related_entity.entity_type,
            related_entity_id=related_entity.entity_id,
        )

    def list_ledger(self, user_id: int) -> list[LedgerEntry]:
        return self.ledger.list_for_user(user_id)

    def _apply(
        self,
        *,
        user_id: int,
        amount: int,
        direction: str,
        operation_type: str,
        related_entity: RelatedEntity,
        commit: bool,
    ) -> LedgerEntry:
        self._validate_amount(amount)

        def operation() -> LedgerEntry:
            existing_entry = self.ledger.get_operation(
                user_id=user_id,
                operation_type=operation_type,
                related_entity_type=related_entity.entity_type,
                related_entity_id=related_entity.entity_id,
            )
            if existing_entry:
                return existing_entry

            wallet = self.wallets.get_by_user_id_for_update(user_id)
            if not wallet:
                wallet = self.wallets.create(user_id=user_id)

            if direction == "debit" and wallet.balance < amount:
                logger.warning(
                    "wallet charge rejected",
                    extra={
                        "user_id": user_id,
                        "amount": amount,
                        "operation_type": operation_type,
                        "related_entity_type": related_entity.entity_type,
                        "related_entity_id": related_entity.entity_id,
                        "balance": wallet.balance,
                    },
                )
                raise InsufficientBalanceError("Insufficient wallet balance")

            if direction == "credit":
                balance_after = wallet.balance + amount
            else:
                balance_after = wallet.balance - amount
            wallet.balance = balance_after

            return self.ledger.create(
                wallet_id=wallet.id,
                user_id=user_id,
                amount=amount,
                direction=direction,
                operation_type=operation_type,
                related_entity_type=related_entity.entity_type,
                related_entity_id=related_entity.entity_id,
                balance_after=balance_after,
            )

        return self._run(operation, commit=commit)

    def _run(self, operation: Callable[[], T], *, commit: bool) -> T:
        if not commit:
            return operation()

        try:
            if self.db.in_transaction():
                result = operation()
                self.db.commit()
                return result

            with self.db.begin():
                return operation()
        except Exception:
            self.db.rollback()
            raise

    @staticmethod
    def _validate_amount(amount: int) -> None:
        if amount <= 0:
            raise BillingError("Amount must be positive")

    @staticmethod
    def _log_entry(message: str, entry: LedgerEntry) -> None:
        logger.info(
            message,
            extra={
                "user_id": entry.user_id,
                "ledger_entry_id": entry.id,
                "wallet_id": entry.wallet_id,
                "amount": entry.amount,
                "direction": entry.direction,
                "operation_type": entry.operation_type,
                "related_entity_type": entry.related_entity_type,
                "related_entity_id": entry.related_entity_id,
                "balance_after": entry.balance_after,
            },
        )
