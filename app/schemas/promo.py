from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.wallet import LedgerEntryResponse, WalletResponse


class PromoRedeemRequest(BaseModel):
    code: str = Field(min_length=1, max_length=64)

    @field_validator("code")
    @classmethod
    def normalize_code(cls, value: str) -> str:
        return value.strip().upper()


class PromoResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    credits: int
    is_active: bool
    expires_at: datetime | None


class PromoRedeemResponse(BaseModel):
    promo: PromoResponse
    wallet: WalletResponse
    ledger_entry: LedgerEntryResponse


class PromoCreateRequest(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    credits: int = Field(gt=0)
    is_active: bool = True
    expires_at: datetime | None = None

    @field_validator("code")
    @classmethod
    def normalize_code(cls, value: str) -> str:
        return value.strip().upper()
