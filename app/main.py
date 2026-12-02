
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import get_settings
from app.routes.health import router as health_router
from app.routes.media import router as media_router
from app.services.platforms.registry import create_platform_registry

settings = get_settings()

app = FastAPI(
    title=f"{settings.APP_NAME} API",
    description=settings.APP_DESCRIPTION,
    version=settings.APP_VERSION,
    docs_url="/docs" if settings.APP_ENV != "production" else None,
    redoc_url="/redoc" if settings.APP_ENV != "production" else None,
)

app.state.platform_registry = create_platform_registry()

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Accept"],
    expose_headers=["Content-Disposition"],
)

app.include_router(health_router)
app.include_router(media_router, prefix=settings.API_V1_PREFIX)


@app.get("/", tags=["Root"])
def home() -> dict[str, str]:
    """Return basic API status."""
    return {
        "message": f"Welcome to {settings.APP_NAME}.com",
        "status": "running",
        "version": settings.APP_VERSION,
    }
