import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.models.ledger_entry import LedgerEntry
from app.models.promo import PromoCode
from app.models.wallet import Wallet
from app.repositories.promos import PromoRepository
from app.services.billing import BillingService, RelatedEntity

logger = logging.getLogger(__name__)


class PromoError(ValueError):
    pass


class PromoNotFoundError(PromoError):
    pass


class PromoInactiveError(PromoError):
    pass


class PromoExpiredError(PromoError):
    pass


class PromoAlreadyRedeemedError(PromoError):
    pass


@dataclass(frozen=True)
class PromoRedeemResult:
    promo: PromoCode
    wallet: Wallet
    ledger_entry: LedgerEntry


@dataclass(frozen=True)
class SeedPromo:
    code: str
    credits: int
    is_active: bool
    expires_at: datetime | None


class PromoService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.promos = PromoRepository(db)

    def redeem(self, *, user_id: int, code: str) -> PromoRedeemResult:
        normalized_code = self._normalize_code(code)

        def operation() -> PromoRedeemResult:
            promo = self.promos.get_by_code(normalized_code)
            if not promo:
                raise PromoNotFoundError("Promo code does not exist")
            self._validate_promo(promo)
            if self.promos.has_redemption(
                user_id=user_id,
                promo_code_id=promo.id,
            ):
                raise PromoAlreadyRedeemedError("Promo code already redeemed")

            self.promos.create_redemption(
                user_id=user_id,
                promo_code_id=promo.id,
            )
            billing = BillingService(self.db)
            entry = billing.credit(
                user_id,
                promo.credits,
                "promo_bonus",
                RelatedEntity(entity_type="promo_code", entity_id=str(promo.id)),
                commit=False,
            )
            wallet = billing.get_or_create_wallet(user_id, commit=False)
            return PromoRedeemResult(promo=promo, wallet=wallet, ledger_entry=entry)

        result = self._run(operation)
        logger.info(
            "promo redeemed",
            extra={
                "user_id": user_id,
                "promo_code_id": result.promo.id,
                "promo_code": result.promo.code,
                "credits": result.promo.credits,
            },
        )
        return result

    def upsert_promo(
        self,
        *,
        code: str,
        credits: int,
        is_active: bool,
        expires_at: datetime | None,
    ) -> PromoCode:
        if credits <= 0:
            raise PromoError("Promo credits must be positive")

        def operation() -> PromoCode:
            return self.promos.upsert_code(
                code=self._normalize_code(code),
                credits=credits,
                is_active=is_active,
                expires_at=expires_at,
            )

        promo = self._run(operation)
        logger.info(
            "promo upserted",
            extra={
                "promo_code_id": promo.id,
                "promo_code": promo.code,
                "credits": promo.credits,
                "is_active": promo.is_active,
                "expires_at": promo.expires_at,
            },
        )
        return promo

    def sync_seed_promos(self, seed_value: str) -> None:
        for seed in self.parse_seed_promos(seed_value):
            self.upsert_promo(
                code=seed.code,
                credits=seed.credits,
                is_active=seed.is_active,
                expires_at=seed.expires_at,
            )

    @classmethod
    def parse_seed_promos(cls, seed_value: str) -> list[SeedPromo]:
        if not seed_value.strip():
            return []

        seed_promos: list[SeedPromo] = []
        for item in seed_value.split(","):
            raw_parts = [part.strip() for part in item.split(":", 3)]
            if len(raw_parts) != 4:
                raise PromoError(
                    "Promo seed entries must use code:credits:active|inactive:expires_at"
                )

            code, raw_credits, raw_status, raw_expires_at = raw_parts
            try:
                credits = int(raw_credits)
            except ValueError as exc:
                raise PromoError("Promo seed credits must be integers") from exc

            status = raw_status.lower()
            if status not in {"active", "inactive"}:
                raise PromoError("Promo seed status must be active or inactive")

            expires_at = None
            if raw_expires_at:
                expires_at = cls._parse_datetime(raw_expires_at)

            seed_promos.append(
                SeedPromo(
                    code=cls._normalize_code(code),
                    credits=credits,
                    is_active=status == "active",
                    expires_at=expires_at,
                )
            )

        return seed_promos

    @staticmethod
    def _normalize_code(code: str) -> str:
        normalized = code.strip().upper()
        if not normalized:
            raise PromoError("Promo code is required")
        return normalized

    @classmethod
    def _validate_promo(cls, promo: PromoCode) -> None:
        if not promo.is_active:
            raise PromoInactiveError("Promo code is inactive")
        if promo.expires_at and cls._as_utc(promo.expires_at) <= datetime.now(UTC):
            raise PromoExpiredError("Promo code is expired")

    @staticmethod
    def _parse_datetime(value: str) -> datetime:
        normalized = value.replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(normalized)
        except ValueError as exc:
            raise PromoError("Promo seed expires_at must be ISO 8601 datetime") from exc
        return parsed

    @staticmethod
    def _as_utc(value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

    def _run[T](self, operation: Callable[[], T]) -> T:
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
