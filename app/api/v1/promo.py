from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.config import settings
from app.db.session import get_db
from app.models.user import User
from app.schemas.promo import (
    PromoCreateRequest,
    PromoRedeemRequest,
    PromoRedeemResponse,
    PromoResponse,
)
from app.services.promo import (
    PromoAlreadyRedeemedError,
    PromoError,
    PromoExpiredError,
    PromoInactiveError,
    PromoNotFoundError,
    PromoService,
)

router = APIRouter(prefix="/promo", tags=["promo"])
admin_router = APIRouter(prefix="/admin/promo", tags=["admin"])


@router.post("/redeem", response_model=PromoRedeemResponse)
def redeem_promo(
    payload: PromoRedeemRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> PromoRedeemResponse:
    try:
        result = PromoService(db).redeem(user_id=current_user.id, code=payload.code)
        return PromoRedeemResponse(
            promo=result.promo,
            wallet=result.wallet,
            ledger_entry=result.ledger_entry,
        )
    except PromoAlreadyRedeemedError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except PromoNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except (PromoInactiveError, PromoExpiredError, PromoError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


@admin_router.post("", response_model=PromoResponse, status_code=status.HTTP_201_CREATED)
def upsert_promo(
    payload: PromoCreateRequest,
    _current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> PromoResponse:
    if not settings.billing_test_mode:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Promo administration is disabled outside billing test mode",
        )

    try:
        return PromoService(db).upsert_promo(
            code=payload.code,
            credits=payload.credits,
            is_active=payload.is_active,
            expires_at=payload.expires_at,
        )
    except PromoError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
