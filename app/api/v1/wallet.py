from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.config import settings
from app.db.session import get_db
from app.models.user import User
from app.schemas.wallet import (
    LedgerEntryResponse,
    TopupRequest,
    TopupResponse,
    WalletResponse,
)
from app.services.billing import BillingError, BillingService, RelatedEntity

router = APIRouter(prefix="/wallet", tags=["wallet"])


@router.get("", response_model=WalletResponse)
def get_wallet(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> WalletResponse:
    return BillingService(db).get_or_create_wallet(current_user.id)


@router.get("/ledger", response_model=list[LedgerEntryResponse])
def get_ledger(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> list[LedgerEntryResponse]:
    return BillingService(db).list_ledger(current_user.id)


@router.post("/topup", response_model=TopupResponse)
def topup(
    payload: TopupRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> TopupResponse:
    if not settings.billing_test_mode:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Wallet topup is disabled outside billing test mode",
        )

    billing = BillingService(db)
    try:
        entry = billing.credit(
            current_user.id,
            payload.amount,
            "test_topup",
            RelatedEntity(
                entity_type="wallet_topup",
                entity_id=payload.idempotency_key,
            ),
        )
    except BillingError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    wallet = billing.get_or_create_wallet(current_user.id)
    return TopupResponse(wallet=wallet, ledger_entry=entry)
