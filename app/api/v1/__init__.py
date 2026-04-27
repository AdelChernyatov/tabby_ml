from app.api.v1.auth import router as auth_router
from app.api.v1.wallet import router as wallet_router

__all__ = ["auth_router", "wallet_router"]
