from fastapi import APIRouter

from app.api.v1.endpoints import (
    appointments,
    catalogue,
    health,
    me,
    organizations,
    products,
    staff,
    workforce,
)

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(me.router)
api_router.include_router(organizations.router)
api_router.include_router(catalogue.router)
api_router.include_router(staff.router)
api_router.include_router(products.router)
api_router.include_router(appointments.router)
api_router.include_router(workforce.router)
