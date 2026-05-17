"""FastAPI route modules."""

from .admin import router as admin_router
from .projects import router as projects_router

__all__ = ["admin_router", "projects_router"]
