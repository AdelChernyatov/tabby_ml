from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.promo import PromoCode, PromoRedemption


class PromoRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get_by_code(self, code: str) -> PromoCode | None:
        return self.db.scalar(select(PromoCode).where(PromoCode.code == code))

    def has_redemption(self, *, user_id: int, promo_code_id: int) -> bool:
        redemption = self.db.scalar(
            select(PromoRedemption).where(
                PromoRedemption.user_id == user_id,
                PromoRedemption.promo_code_id == promo_code_id,
            )
        )
        return redemption is not None

    def create_redemption(self, *, user_id: int, promo_code_id: int) -> PromoRedemption:
        redemption = PromoRedemption(user_id=user_id, promo_code_id=promo_code_id)
        self.db.add(redemption)
        self.db.flush()
        return redemption

    def upsert_code(
        self,
        *,
        code: str,
        credits: int,
        is_active: bool,
        expires_at: datetime | None,
    ) -> PromoCode:
        promo = self.get_by_code(code)
        if promo:
            promo.credits = credits
            promo.is_active = is_active
            promo.expires_at = expires_at
            self.db.flush()
            return promo

        promo = PromoCode(
            code=code,
            credits=credits,
            is_active=is_active,
            expires_at=expires_at,
        )
        self.db.add(promo)
        self.db.flush()
        return promo
