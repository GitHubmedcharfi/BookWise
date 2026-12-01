from fastapi import APIRouter

from app.modules.businesses.router import router as businesses_router
from app.modules.users.router import auth_router, users_router

api_router = APIRouter()
api_router.include_router(auth_router, prefix="/auth", tags=["auth"])
api_router.include_router(users_router, prefix="/users", tags=["users"])
api_router.include_router(businesses_router)
