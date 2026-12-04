from fastapi import APIRouter

from app.modules.availability.router import router as availability_router
from app.modules.businesses.router import business_hours_router
from app.modules.businesses.router import router as businesses_router
from app.modules.services.router import router as services_router
from app.modules.staff.router import (
    staff_router,
    staff_schedule_router,
    staff_services_router,
)
from app.modules.users.router import auth_router, users_router

api_router = APIRouter()
api_router.include_router(auth_router, prefix="/auth", tags=["Authentication"])
api_router.include_router(users_router, prefix="/users", tags=["Users"])
api_router.include_router(businesses_router)
api_router.include_router(business_hours_router)
api_router.include_router(services_router)
api_router.include_router(staff_router)
api_router.include_router(staff_services_router)
api_router.include_router(staff_schedule_router)
api_router.include_router(availability_router)
