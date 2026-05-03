from app.api.v1.auth import router as auth_router
from app.api.v1.promo import admin_router as admin_promo_router
from app.api.v1.promo import router as promo_router
from app.api.v1.training import router as training_router
from app.api.v1.wallet import router as wallet_router

__all__ = [
    "admin_promo_router",
    "auth_router",
    "promo_router",
    "training_router",
    "wallet_router",
]
