"""FastAPI route modules."""

from .admin import router as admin_router
from .image_analyses import router as image_analyses_router
from .projects import router as projects_router

__all__ = ["admin_router", "image_analyses_router", "projects_router"]
