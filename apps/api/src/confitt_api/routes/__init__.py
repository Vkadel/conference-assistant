"""FastAPI route modules."""

from .admin import router as admin_router
from .design_styles import router as design_styles_router
from .image_analyses import router as image_analyses_router
from .projects import router as projects_router
from .slides import router as slides_router

__all__ = [
    "admin_router",
    "design_styles_router",
    "image_analyses_router",
    "projects_router",
    "slides_router",
]
