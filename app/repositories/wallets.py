from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.wallet import Wallet


class WalletRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get_by_user_id(self, user_id: int) -> Wallet | None:
        return self.db.scalar(select(Wallet).where(Wallet.user_id == user_id))

    def get_by_user_id_for_update(self, user_id: int) -> Wallet | None:
        return self.db.scalar(
            select(Wallet).where(Wallet.user_id == user_id).with_for_update()
        )

    def create(self, *, user_id: int, balance: int = 0) -> Wallet:
        wallet = Wallet(user_id=user_id, balance=balance)
        self.db.add(wallet)
        self.db.flush()
        return wallet
