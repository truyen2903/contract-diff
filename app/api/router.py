from fastapi import APIRouter

from app.api.routes import comparisons, documents, health, scan_ocr, structured

api_router = APIRouter()

api_router.include_router(
    health.router,
    prefix="/health",
    tags=["Health"]
)

api_router.include_router(
    comparisons.router,
    prefix="/comparisons",
    tags=["Comparisons"]
)
api_router.include_router(
    documents.router,
    prefix="/documents",
    tags=["Documents"]
)
api_router.include_router(
    structured.router,
    prefix="/comparisons/structured",
    tags=["Structured comparisons"]
)

api_router.include_router(scan_ocr.router)
