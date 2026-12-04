from app.api.routes.health import router as health_router
from app.api.routes.projects import router as projects_router
from app.api.routes.agents import router as agents_router
from app.api.routes.files import router as files_router
from app.api.routes.tests import router as tests_router
from app.api.routes.rag import router as rag_router

__all__ = [
    "health_router",
    "projects_router",
    "agents_router",
    "files_router",
    "tests_router",
    "rag_router",
]
