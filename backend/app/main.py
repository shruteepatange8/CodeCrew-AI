from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
import logging
from app.core.config import settings
from app.database.base import Base
from app.database.session import engine
from app.api.routes import health_router, projects_router, agents_router, files_router, tests_router

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)

# Initialize database tables (creates projects, agent_runs, test_runs, test_results)
Base.metadata.create_all(bind=engine)

app = FastAPI(
    title=settings.PROJECT_NAME,
    description="CodeCrew AI - Multi-Agent Software Engineering Platform API",
    version="0.4.0",
    docs_url="/docs",
    redoc_url="/redoc"
)

# Configure CORS
if settings.CORS_ORIGINS:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[str(origin) for origin in settings.CORS_ORIGINS],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )


@app.get("/", summary="Root Endpoint")
def read_root():
    return {
        "message": f"Welcome to {settings.PROJECT_NAME} API",
        "version": "0.4.0 (Phase 4: Testing Agent & Execution)",
        "docs": "/docs",
        "health": f"{settings.API_V1_STR}/health"
    }


# Include Routers
app.include_router(health_router, prefix=settings.API_V1_STR)
app.include_router(projects_router, prefix=settings.API_V1_STR)
app.include_router(agents_router, prefix=settings.API_V1_STR)
app.include_router(files_router, prefix=settings.API_V1_STR)
app.include_router(tests_router, prefix=settings.API_V1_STR)
