from fastapi import APIRouter

router = APIRouter()


@router.get("/health", summary="Health Check")
def health_check():
    """
    Service health check endpoint.
    Returns status: ok and service name.
    """
    return {
        "status": "ok",
        "service": "CodeCrew AI API"
    }
