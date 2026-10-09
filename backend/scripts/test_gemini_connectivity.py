"""
Minimal Gemini Connectivity Test
---------------------------------
Diagnoses:
  1. API key / authentication error
  2. Network / connection error
  3. SSL handshake timeout
  4. Model / API error (e.g. model name does not exist)
"""

import os, sys, ssl, socket, time, logging
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
log = logging.getLogger("gemini-test")

GEMINI_HOST = "generativelanguage.googleapis.com"
GEMINI_PORT = 443
TIMEOUT = 15

def check_config():
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    model   = os.getenv("GEMINI_MODEL", "").strip()
    log.info("=== [1] Configuration ===")
    if not api_key:
        log.error("AUTH_ERROR - GEMINI_API_KEY is empty or not set.")
        return None, None
    log.info("GEMINI_API_KEY prefix: %s (length=%d)", api_key[:8], len(api_key))
    log.info("GEMINI_MODEL: %s", model or "(empty)")
    if not api_key.startswith("AIza"):
        log.warning("LIKELY AUTH_ERROR - API key does not start with 'AIza'. Keys starting with 'AQ.' are OAuth tokens, NOT Gemini API keys. Get a real key at https://aistudio.google.com/app/apikey")
    else:
        log.info("API key format OK (starts with AIza)")
    known = {"gemini-2.5-flash","gemini-2.5-pro","gemini-1.5-flash","gemini-1.5-pro","gemini-2.0-flash"}
    if model and model not in known:
        log.warning("POSSIBLE MODEL_ERROR - '%s' is not a recognised model. Valid: %s", model, ", ".join(sorted(known)))
    return api_key, model or "gemini-2.5-flash"

def check_tcp():
    log.info("=== [2] TCP to %s:%d ===", GEMINI_HOST, GEMINI_PORT)
    try:
        t = time.monotonic()
        s = socket.create_connection((GEMINI_HOST, GEMINI_PORT), timeout=TIMEOUT)
        s.close()
        log.info("OK - TCP connected in %.2fs", time.monotonic()-t)
        return True
    except socket.timeout:
        log.error("NETWORK_TIMEOUT - TCP timed out after %ds", TIMEOUT); return False
    except OSError as e:
        log.error("NETWORK_ERROR - %s", e); return False

def check_ssl():
    log.info("=== [3] SSL Handshake to %s ===", GEMINI_HOST)
    try:
        ctx = ssl.create_default_context()
        t = time.monotonic()
        with ctx.wrap_socket(socket.create_connection((GEMINI_HOST, GEMINI_PORT), timeout=TIMEOUT), server_hostname=GEMINI_HOST) as s:
            log.info("OK - TLS %s handshake in %.2fs", s.version(), time.monotonic()-t)
        return True
    except ssl.SSLError as e:
        log.error("SSL_ERROR - %s", e); return False
    except socket.timeout:
        log.error("SSL_HANDSHAKE_TIMEOUT - TLS handshake to %s timed out. Check proxy/firewall/VPN.", GEMINI_HOST); return False
    except OSError as e:
        log.error("NETWORK_ERROR during SSL - %s", e); return False

def check_https():
    log.info("=== [4] HTTPS GET to %s ===", GEMINI_HOST)
    try:
        import httpx
        t = time.monotonic()
        r = httpx.get(f"https://{GEMINI_HOST}/", timeout=TIMEOUT, follow_redirects=True)
        log.info("OK - HTTP %d in %.2fs", r.status_code, time.monotonic()-t)
        return True
    except Exception as e:
        log.error("HTTPS_ERROR - %s: %s", type(e).__name__, e); return False

def check_gemini_api(api_key, model):
    log.info("=== [5] Minimal Gemini API call (model=%s) ===", model)
    try:
        from google import genai
        from google.genai import types
        client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=TIMEOUT*1000))
        t = time.monotonic()
        resp = client.models.generate_content(
            model=model,
            contents="Reply with exactly: GEMINI_OK",
            config=types.GenerateContentConfig(temperature=0.0, max_output_tokens=16),
        )
        text = (resp.text or "").strip()
        log.info("SUCCESS - Got '%s' in %.2fs", text, time.monotonic()-t)
        return True
    except Exception as e:
        err = str(e)
        if any(t in err.lower() for t in ["invalid api key","api_key_invalid","api key not valid"]):
            label="AUTH_ERROR"
        elif "401" in err or "403" in err:
            label="AUTH_ERROR"
        elif "404" in err or "not found" in err.lower():
            label=f"MODEL_ERROR - model '{model}' not found"
        elif "handshake" in err.lower():
            label="SSL_HANDSHAKE_TIMEOUT"
        elif "timed out" in err.lower() or "timeout" in err.lower():
            label="NETWORK_TIMEOUT"
        elif "connection" in err.lower():
            label="CONNECTION_ERROR"
        else:
            label="UNKNOWN_ERROR"
        log.error("FAIL: %s - %s: %s", label, type(e).__name__, err[:600])
        return False

def check_proxy():
    log.info("=== [6] Proxy/env ===")
    for v in ["HTTP_PROXY","HTTPS_PROXY","http_proxy","https_proxy","NO_PROXY","ALL_PROXY"]:
        val = os.getenv(v)
        log.info("  %s = %s", v, val or "(not set)")

def main():
    print("\n" + "="*60)
    print("  Gemini Connectivity Diagnostic")
    print("="*60)
    api_key, model = check_config()
    print()
    check_proxy()
    print()
    tcp   = check_tcp()
    print()
    ssl_  = check_ssl() if tcp else False
    print()
    https = check_https() if tcp else False
    print()
    api   = check_gemini_api(api_key, model) if api_key else False
    print("\n" + "="*60)
    print("  SUMMARY")
    print("="*60)
    print(f"  Config/API Key   : {'OK' if api_key else 'FAIL'}")
    print(f"  TCP Connectivity : {'OK' if tcp else 'FAIL'}")
    print(f"  SSL Handshake    : {'OK' if ssl_ else 'FAIL'}")
    print(f"  HTTPS Reachable  : {'OK' if https else 'FAIL'}")
    print(f"  Gemini API Call  : {'OK (GEMINI_OK)' if api else 'FAIL'}")
    print("="*60)
    sys.exit(0 if api else 1)

if __name__ == "__main__":
    main()
