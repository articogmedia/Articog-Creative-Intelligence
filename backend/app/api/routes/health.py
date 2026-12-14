from fastapi import APIRouter

from app.api.deps import CurrentUserDep

router = APIRouter(tags=["health"])


@router.get("/health", summary="API liveness")
def health(user: CurrentUserDep) -> dict[str, str]:
    del user
    return {
        "status": "ok",
        "service": "articog-review-api",
        "processing": "not_configured",
    }
