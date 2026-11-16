from fastapi import APIRouter

from app.api.v1.endpoints import health, me, organizations

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(me.router)
api_router.include_router(organizations.router)
