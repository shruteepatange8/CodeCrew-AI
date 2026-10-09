import json
import socket

import httpx
from google import genai
from google.genai import types

from app.core.config import settings


def classify_error(exc: Exception) -> str:
    msg = str(exc)
    low = msg.lower()

    if any(token in low for token in ["api key", "unauth", "permission", "401", "403"]):
        return f"AUTH_ERROR: {msg}"
    if "handshake" in low and "timed out" in low:
        return f"SSL_HANDSHAKE_TIMEOUT: {msg}"
    if isinstance(exc, (socket.timeout, TimeoutError)) or "timed out" in low:
        return f"NETWORK_TIMEOUT: {msg}"
    if any(token in low for token in ["connection", "dns", "name resolution", "remote end closed"]):
        return f"NETWORK_CONNECTION_ERROR: {msg}"
    if any(token in low for token in ["model", "404", "invalid argument"]):
        return f"MODEL_API_ERROR: {msg}"
    return f"UNKNOWN_ERROR ({type(exc).__name__}): {msg}"


def run_sdk_test() -> str:
    client = genai.Client(
        api_key=settings.GEMINI_API_KEY,
        http_options=types.HttpOptions(timeout=20.0),
    )
    cfg = types.GenerateContentConfig(
        temperature=0,
        max_output_tokens=16,
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
    )
    resp = client.models.generate_content(
        model=settings.GEMINI_MODEL,
        contents="Reply with exactly: GEMINI_OK",
        config=cfg,
    )
    return (resp.text or "").strip()


def run_rest_test() -> str:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{settings.GEMINI_MODEL}:generateContent"
    params = {"key": settings.GEMINI_API_KEY}
    payload = {
        "contents": [{"parts": [{"text": "Reply with exactly: GEMINI_OK"}]}],
        "generationConfig": {
            "temperature": 0,
            "maxOutputTokens": 16,
        },
    }
    with httpx.Client(timeout=20.0) as client:
        r = client.post(url, params=params, json=payload)
    if r.status_code >= 400:
        raise RuntimeError(f"REST {r.status_code}: {r.text[:400]}")
    data = r.json()
    candidates = data.get("candidates") or []
    if not candidates:
        return ""
    parts = ((candidates[0].get("content") or {}).get("parts") or [])
    return "".join(part.get("text", "") for part in parts if isinstance(part, dict)).strip()


def main() -> None:
    print("MODEL", settings.GEMINI_MODEL)
    print("API_KEY_SET", bool((settings.GEMINI_API_KEY or "").strip()))

    try:
        sdk = run_sdk_test()
        print("SDK_RESULT", json.dumps(sdk))
    except Exception as exc:
        print("SDK_RESULT", classify_error(exc))

    try:
        rest = run_rest_test()
        print("REST_RESULT", json.dumps(rest))
    except Exception as exc:
        print("REST_RESULT", classify_error(exc))


if __name__ == "__main__":
    main()
