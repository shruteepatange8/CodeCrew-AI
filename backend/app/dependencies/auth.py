import os
import firebase_admin
from firebase_admin import auth, credentials
from fastapi import Depends, Header, HTTPException, status

# Initialize Firebase Admin SDK once
_firebase_app = None

def init_firebase():
    global _firebase_app
    if _firebase_app is None:
        sa_path = os.getenv("FIREBASE_SA_PATH")
        if not sa_path:
            raise RuntimeError("FIREBASE_SA_PATH environment variable not set for Firebase Admin SDK.")
        if not os.path.isfile(sa_path):
            raise RuntimeError(f"Firebase service account file not found at {sa_path}")
        cred = credentials.Certificate(sa_path)
        _firebase_app = firebase_admin.initialize_app(cred)
    return _firebase_app

# Ensure initialization at import
init_firebase()

async def get_current_user(authorization: str = Header(None)) -> str:
    """FastAPI dependency that validates Firebase ID token.
    Returns the UID of the authenticated user.
    Raises 401 HTTPException on missing/invalid token.
    """
    if not authorization:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authorization header missing",
        )
    try:
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not token:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid Authorization header format",
            )
        decoded_token = auth.verify_id_token(token)
        uid = decoded_token.get("uid")
        if not uid:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token does not contain uid",
            )
        return uid
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token",
        )
