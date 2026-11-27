from fastapi import APIRouter

from app.api.v1.endpoints import (
    access,
    agents,
    appointments,
    billing,
    catalogue,
    customer_directory,
    engagement,
    feedback,
    finance,
    health,
    inventory,
    me,
    organizations,
    payroll,
    portal,
    products,
    public,
    reports,
    scenarios,
    staff,
    vision,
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
api_router.include_router(billing.router)
api_router.include_router(inventory.router)
api_router.include_router(access.router)
api_router.include_router(customer_directory.router)
api_router.include_router(finance.router)
api_router.include_router(payroll.router)
api_router.include_router(feedback.router)
api_router.include_router(engagement.router)
api_router.include_router(scenarios.router)
api_router.include_router(vision.router)
api_router.include_router(reports.router)
api_router.include_router(agents.router)
api_router.include_router(portal.enroll_router)
api_router.include_router(portal.router)
api_router.include_router(public.router)
api_router.include_router(public.links)
api_router.include_router(public.review_links)
