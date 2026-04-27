from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class LedgerEntry(Base):
    __tablename__ = "ledger_entries"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_ledger_entries_amount_positive"),
        CheckConstraint(
            "direction in ('credit', 'debit')",
            name="ck_ledger_entries_direction",
        ),
        UniqueConstraint(
            "user_id",
            "related_entity_type",
            "related_entity_id",
            "operation_type",
            name="uq_ledger_entries_idempotency",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    wallet_id: Mapped[int] = mapped_column(
        ForeignKey("wallets.id", ondelete="CASCADE"),
        index=True,
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
    )
    amount: Mapped[int] = mapped_column(Integer)
    direction: Mapped[str] = mapped_column(String(16))
    operation_type: Mapped[str] = mapped_column(String(64), index=True)
    related_entity_type: Mapped[str] = mapped_column(String(64))
    related_entity_id: Mapped[str] = mapped_column(String(128))
    balance_after: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
