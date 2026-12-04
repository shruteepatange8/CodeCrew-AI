import logging
import os
from threading import Lock

import firebase_admin
from firebase_admin import auth, credentials
from firebase_admin.exceptions import FirebaseError
from fastapi import Header, HTTPException, status

_firebase_app = None
_firebase_lock = Lock()
logger = logging.getLogger(__name__)


def init_firebase():
    """Return the default Admin app, initializing it once across worker threads."""
    global _firebase_app
    with _firebase_lock:
        if _firebase_app is not None:
            return _firebase_app

        expected_project_id = os.getenv("FIREBASE_PROJECT_ID")
        try:
            app = firebase_admin.get_app()
        except ValueError:
            service_account_path = os.getenv("FIREBASE_SA_PATH")
            if not service_account_path or not os.path.isfile(service_account_path):
                raise RuntimeError("Firebase Admin service-account configuration is unavailable.")

            credential = credentials.Certificate(service_account_path)
            credential_project_id = getattr(credential, "project_id", None)
            if (
                expected_project_id
                and credential_project_id
                and expected_project_id != credential_project_id
            ):
                raise RuntimeError("Firebase project configuration does not match the service account.")

            project_id = expected_project_id or credential_project_id
            options = {"projectId": project_id} if project_id else None
            app = firebase_admin.initialize_app(credential, options=options)

        if expected_project_id and app.project_id != expected_project_id:
            raise RuntimeError("Firebase Admin app is configured for a different project.")

        _firebase_app = app
    return _firebase_app


async def get_current_user(authorization: str = Header(None)) -> str:
    """Validate a Firebase ID token and return its user UID."""
    if not authorization:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authorization header missing",
        )

    parts = authorization.split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Authorization header format",
        )

    try:
        firebase_app = init_firebase()
    except (OSError, RuntimeError, ValueError, FirebaseError) as exc:
        logger.error("Firebase Admin initialization failed (%s).", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication service is unavailable.",
        ) from exc

    try:
        decoded_token = auth.verify_id_token(parts[1], app=firebase_app)
    except (auth.InvalidIdTokenError, auth.ExpiredIdTokenError, auth.RevokedIdTokenError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token",
        ) from exc
    except FirebaseError as exc:
        logger.error("Firebase ID token verification failed (%s).", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication service is unavailable.",
        ) from exc

    uid = decoded_token.get("uid")
    if not uid:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token",
        )
    return uid
