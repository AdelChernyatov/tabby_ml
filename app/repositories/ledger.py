from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.models.ledger_entry import LedgerEntry


class LedgerRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get_operation(
        self,
        *,
        user_id: int,
        operation_type: str,
        related_entity_type: str,
        related_entity_id: str,
    ) -> LedgerEntry | None:
        return self.db.scalar(
            select(LedgerEntry).where(
                LedgerEntry.user_id == user_id,
                LedgerEntry.operation_type == operation_type,
                LedgerEntry.related_entity_type == related_entity_type,
                LedgerEntry.related_entity_id == related_entity_id,
            )
        )

    def list_for_user(self, user_id: int) -> list[LedgerEntry]:
        return list(
            self.db.scalars(
                select(LedgerEntry)
                .where(LedgerEntry.user_id == user_id)
                .order_by(desc(LedgerEntry.created_at), desc(LedgerEntry.id))
            )
        )

    def create(
        self,
        *,
        wallet_id: int,
        user_id: int,
        amount: int,
        direction: str,
        operation_type: str,
        related_entity_type: str,
        related_entity_id: str,
        balance_after: int,
    ) -> LedgerEntry:
        entry = LedgerEntry(
            wallet_id=wallet_id,
            user_id=user_id,
            amount=amount,
            direction=direction,
            operation_type=operation_type,
            related_entity_type=related_entity_type,
            related_entity_id=related_entity_id,
            balance_after=balance_after,
        )
        self.db.add(entry)
        self.db.flush()
        return entry
