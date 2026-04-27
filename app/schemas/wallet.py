from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class WalletResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    balance: int
    created_at: datetime
    updated_at: datetime


class LedgerEntryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    amount: int
    direction: str
    operation_type: str
    related_entity_type: str
    related_entity_id: str
    balance_after: int
    created_at: datetime


class TopupRequest(BaseModel):
    amount: int = Field(gt=0)
    idempotency_key: str = Field(min_length=1, max_length=128)


class TopupResponse(BaseModel):
    wallet: WalletResponse
    ledger_entry: LedgerEntryResponse
