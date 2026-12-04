from fastapi import FastAPI

from app.api.v1.router import api_router
from app.core.config import settings
from app.core.error_handlers import register_exception_handlers

OPENAPI_TAGS = [
    {
        "name": "Authentication",
        "description": "Registration, login, token refresh, logout, password reset.",
    },
    {
        "name": "Users",
        "description": "Authenticated user profile operations.",
    },
    {
        "name": "Businesses",
        "description": (
            "Barbershop business profiles, ownership, membership listing, and lifecycle status."
        ),
    },
    {
        "name": "Staff",
        "description": ("Staff membership, profiles, contact details, and activation status."),
    },
    {
        "name": "Services",
        "description": ("Business service catalogue and staff-to-service assignments."),
    },
    {
        "name": "Schedules",
        "description": (
            "Weekly business opening hours, staff working hours, and dated schedule exceptions."
        ),
    },
    {
        "name": "Availability",
        "description": (
            "Public advisory slot search. Slots are not held or reserved; "
            "bookings are out of scope."
        ),
    },
    {
        "name": "Health",
        "description": "Service liveness checks.",
    },
]


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        description=(
            "BookWise appointment-booking API for barbershop businesses. "
            "Business and staff management endpoints are scoped to `/api/v1`."
        ),
        openapi_tags=OPENAPI_TAGS,
    )
    register_exception_handlers(app)

    @app.get(
        "/health",
        tags=["Health"],
        summary="Health check",
        description="Return service liveness status.",
    )
    def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(api_router, prefix="/api/v1")
    return app


app = create_app()
