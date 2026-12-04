from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
import logging
from app.core.config import settings
from app.database.base import Base
from app.database.session import engine
from app.api.routes import health_router, projects_router, agents_router, files_router, tests_router, rag_router
from sqlalchemy import inspect, text
from sqlalchemy.sql.sqltypes import Boolean, DateTime, Float, Integer, String, Text

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)

# Initialize database tables (creates projects, agent_runs, test_runs, test_results)
Base.metadata.create_all(bind=engine)


def ensure_sqlite_schema() -> None:
    """Add missing SQLite columns without recreating or deleting existing data."""
    if engine.dialect.name != "sqlite":
        return

    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    with engine.begin() as connection:
        for table_name, table in Base.metadata.tables.items():
            if table_name not in existing_tables:
                continue
            existing_columns = {
                column["name"]
                for column in inspector.get_columns(table_name)
            }
            for column in table.columns:
                if column.name in existing_columns or column.primary_key:
                    continue

                column_type = column.type.compile(dialect=engine.dialect)
                clause = ""
                if not column.nullable:
                    if isinstance(column.type, (Integer, Float, Boolean)):
                        clause = " NOT NULL DEFAULT 0"
                    elif isinstance(column.type, DateTime):
                        clause = " NOT NULL DEFAULT '1970-01-01 00:00:00'"
                    elif isinstance(column.type, (String, Text)):
                        clause = " NOT NULL DEFAULT ''"
                connection.execute(
                    text(
                        f'ALTER TABLE "{table_name}" ADD COLUMN '
                        f'"{column.name}" {column_type}{clause}'
                    )
                )


ensure_sqlite_schema()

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
app.include_router(rag_router, prefix=settings.API_V1_STR)


@app.on_event("startup")
def recover_interrupted_workflows():
    from app.database.session import SessionLocal
    from app.services.agent_service import mark_stale_workflow_executions

    db = SessionLocal()
    try:
        count = mark_stale_workflow_executions(db)
        if count:
            logging.getLogger(__name__).warning("Marked %s interrupted workflow executions as failed.", count)
    finally:
        db.close()
