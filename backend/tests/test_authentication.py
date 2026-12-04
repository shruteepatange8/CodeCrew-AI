import asyncio
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace
import time

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from firebase_admin import auth

from app.dependencies import auth as auth_dependency
from app.dependencies.auth import get_current_user
from app.main import app


client = TestClient(app)


@pytest.mark.parametrize(
    ("header", "expected_detail"),
    [
        (None, "Authorization header missing"),
        ("Basic invalid-token", "Invalid Authorization header format"),
        ("Bearer", "Invalid Authorization header format"),
        ("Bearer token extra", "Invalid Authorization header format"),
        ("Bearer  ", "Invalid Authorization header format"),
    ],
)
def test_malformed_authorization_headers_are_rejected_before_verification(
    monkeypatch, header, expected_detail
):
    monkeypatch.setattr(
        auth_dependency,
        "init_firebase",
        lambda: pytest.fail("Firebase must not initialize for malformed headers."),
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(get_current_user(header))

    assert error.value.status_code == 401
    assert error.value.detail == expected_detail


def test_valid_token_uses_the_initialized_firebase_app(monkeypatch):
    firebase_app = object()
    verify_calls = []
    monkeypatch.setattr(auth_dependency, "init_firebase", lambda: firebase_app)
    monkeypatch.setattr(
        auth_dependency.auth,
        "verify_id_token",
        lambda token, app: verify_calls.append((token, app)) or {"uid": "firebase-user"},
    )

    uid = asyncio.run(get_current_user("Bearer valid-id-token"))

    assert uid == "firebase-user"
    assert verify_calls == [("valid-id-token", firebase_app)]


def test_malformed_firebase_token_returns_401(monkeypatch):
    seen_tokens = []
    monkeypatch.setattr(auth_dependency, "init_firebase", lambda: object())

    def reject_malformed_token(token, app):
        seen_tokens.append(token)
        raise auth.InvalidIdTokenError("malformed JWT")

    monkeypatch.setattr(auth_dependency.auth, "verify_id_token", reject_malformed_token)

    with pytest.raises(HTTPException) as error:
        asyncio.run(get_current_user("Bearer not-a-jwt"))

    assert error.value.status_code == 401
    assert seen_tokens == ["not-a-jwt"]


@pytest.mark.parametrize(
    "verification_error",
    [
        auth.InvalidIdTokenError("invalid signature or claims"),
        auth.ExpiredIdTokenError("token expired", ValueError("expired")),
        auth.RevokedIdTokenError("token revoked"),
    ],
)
def test_invalid_or_expired_tokens_return_401(monkeypatch, verification_error):
    monkeypatch.setattr(auth_dependency, "init_firebase", lambda: object())

    def reject_token(_token, app):
        raise verification_error

    monkeypatch.setattr(auth_dependency.auth, "verify_id_token", reject_token)

    with pytest.raises(HTTPException) as error:
        asyncio.run(get_current_user("Bearer invalid-id-token"))

    assert error.value.status_code == 401
    assert error.value.detail == "Invalid or expired authentication token"


def test_invalid_firebase_project_configuration_is_reported_as_unavailable(monkeypatch):
    monkeypatch.setattr(
        auth_dependency,
        "init_firebase",
        lambda: (_ for _ in ()).throw(RuntimeError("project mismatch")),
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(get_current_user("Bearer valid-id-token"))

    assert error.value.status_code == 503
    assert error.value.detail == "Authentication service is unavailable."


def test_admin_initialization_is_thread_safe_and_project_bound(monkeypatch):
    firebase_app = SimpleNamespace(project_id="code-crew-cf91a")
    initialize_started = Event()
    initialization_count = 0
    auth_dependency._firebase_app = None
    monkeypatch.setenv("FIREBASE_SA_PATH", "credential-file-not-read-by-test")
    monkeypatch.setenv("FIREBASE_PROJECT_ID", "code-crew-cf91a")
    monkeypatch.setattr(auth_dependency.os.path, "isfile", lambda _path: True)
    monkeypatch.setattr(
        auth_dependency.firebase_admin,
        "get_app",
        lambda: (_ for _ in ()).throw(ValueError("no default app")),
    )
    monkeypatch.setattr(
        auth_dependency.credentials,
        "Certificate",
        lambda _path: SimpleNamespace(project_id="code-crew-cf91a"),
    )

    def initialize(_credential, options):
        nonlocal initialization_count
        initialization_count += 1
        assert options == {"projectId": "code-crew-cf91a"}
        initialize_started.set()
        time.sleep(0.02)
        return firebase_app

    monkeypatch.setattr(auth_dependency.firebase_admin, "initialize_app", initialize)
    try:
        with ThreadPoolExecutor(max_workers=8) as executor:
            results = list(executor.map(lambda _index: auth_dependency.init_firebase(), range(8)))

        assert initialize_started.is_set()
        assert initialization_count == 1
        assert all(result is firebase_app for result in results)
    finally:
        auth_dependency._firebase_app = None


def test_admin_initialization_rejects_mismatched_service_account_project(monkeypatch):
    auth_dependency._firebase_app = None
    monkeypatch.setenv("FIREBASE_SA_PATH", "credential-file-not-read-by-test")
    monkeypatch.setenv("FIREBASE_PROJECT_ID", "code-crew-cf91a")
    monkeypatch.setattr(auth_dependency.os.path, "isfile", lambda _path: True)
    monkeypatch.setattr(
        auth_dependency.firebase_admin,
        "get_app",
        lambda: (_ for _ in ()).throw(ValueError("no default app")),
    )
    monkeypatch.setattr(
        auth_dependency.credentials,
        "Certificate",
        lambda _path: SimpleNamespace(project_id="different-project"),
    )
    monkeypatch.setattr(
        auth_dependency.firebase_admin,
        "initialize_app",
        lambda *_args, **_kwargs: pytest.fail("Mismatched credentials must not initialize."),
    )
    try:
        with pytest.raises(RuntimeError, match="does not match"):
            auth_dependency.init_firebase()
    finally:
        auth_dependency._firebase_app = None


def test_protected_projects_api_accepts_a_verified_firebase_token(monkeypatch):
    original_override = app.dependency_overrides.pop(get_current_user, None)
    firebase_app = object()
    verified = []
    monkeypatch.setattr(auth_dependency, "init_firebase", lambda: firebase_app)
    monkeypatch.setattr(
        auth_dependency.auth,
        "verify_id_token",
        lambda token, app: verified.append((token, app)) or {"uid": "verified-user"},
    )
    try:
        response = client.get(
            "/api/projects",
            headers={"Authorization": "Bearer valid-protected-route-token"},
        )
    finally:
        if original_override is not None:
            app.dependency_overrides[get_current_user] = original_override

    assert response.status_code == 200
    assert isinstance(response.json(), list)
    assert verified == [("valid-protected-route-token", firebase_app)]
