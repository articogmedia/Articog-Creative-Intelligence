from fastapi import APIRouter

router = APIRouter(tags=["health"])


@router.get("/health", summary="API liveness")
def health() -> dict[str, str]:
    return {
        "status": "ok",
        "service": "articog-review-api",
        "processing": "not_configured",
    }
