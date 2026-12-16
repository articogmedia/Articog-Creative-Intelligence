import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes.approvals import router as approvals_router
from app.api.routes.audit import router as audit_router
from app.api.routes.auth import router as auth_router
from app.api.routes.assets import router as assets_router
from app.api.routes.client_reports import router as client_reports_router
from app.api.routes.delivery_profiles import router as delivery_profiles_router
from app.api.routes.findings import router as findings_router
from app.api.routes.film import router as film_router
from app.api.routes.health import router as health_router
from app.api.routes.jobs import router as jobs_router
from app.api.routes.label_rights import router as label_rights_router
from app.api.routes.outcomes import router as outcomes_router
from app.api.routes.projects import router as projects_router
from app.api.routes.retention import router as retention_router
from app.api.routes.rubrics import router as rubrics_router
from app.api.routes.versions import router as versions_router
from app.core.config import get_settings

settings = get_settings()
logger = logging.getLogger("articog.api")

app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    description="Authenticated project, asset, review-job and evidence API.",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Confirm-Delete"],
)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, error: RequestValidationError) -> JSONResponse:
    del request, error
    return JSONResponse(
        status_code=422,
        content={"detail": {"code": "VALIDATION_ERROR", "message": "The request does not match the API schema."}},
    )


@app.exception_handler(Exception)
async def internal_error_handler(request: Request, error: Exception) -> JSONResponse:
    logger.exception("Unhandled API error for %s", _safe_log_path(request.url.path), exc_info=error)
    return JSONResponse(
        status_code=500,
        content={"detail": {"code": "INTERNAL_ERROR", "message": "The request could not be completed."}},
    )


def _safe_log_path(path: str) -> str:
    prefix = "/api/v1/client-reports/"
    if path.startswith(prefix):
        remainder = path[len(prefix):]
        _, separator, suffix = remainder.partition("/")
        return f"{prefix}[redacted]{separator}{suffix}"
    return path


app.include_router(auth_router, prefix="/api/v1")
app.include_router(health_router)
for router in (
    projects_router,
    approvals_router,
    assets_router,
    client_reports_router,
    delivery_profiles_router,
    jobs_router,
    findings_router,
    film_router,
    label_rights_router,
    versions_router,
    retention_router,
    rubrics_router,
    audit_router,
    outcomes_router,
):
    app.include_router(router, prefix="/api/v1")
