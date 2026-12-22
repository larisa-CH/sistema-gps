"""Hash de contraseñas y cookies de sesión firmadas."""
import base64
import hashlib
import hmac
import os
import secrets
import time

from fastapi import HTTPException, Request

ITERATIONS = 310_000
SESSION_DAYS = 14


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, ITERATIONS)
    return f"pbkdf2_sha256${ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algorithm, iterations, salt_hex, expected = stored.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iterations)).hex()
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


def _secret() -> bytes:
    value = os.getenv("SESSION_SECRET", "cambia-esta-clave-solo-para-desarrollo")
    if os.getenv("RENDER") and value == "cambia-esta-clave-solo-para-desarrollo":
        raise RuntimeError("Define SESSION_SECRET en las variables de entorno del servidor.")
    return value.encode("utf-8")


def create_session(user_id: int) -> str:
    payload = f"{user_id}:{int(time.time()) + SESSION_DAYS * 86400}".encode()
    body = base64.urlsafe_b64encode(payload).decode().rstrip("=")
    signature = hmac.new(_secret(), body.encode(), hashlib.sha256).hexdigest()
    return f"{body}.{signature}"


def user_id_from_request(request: Request) -> int | None:
    token = request.cookies.get("sis_session", "")
    try:
        body, signature = token.split(".", 1)
        expected = hmac.new(_secret(), body.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            return None
        raw = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)).decode()
        user_id, expires = map(int, raw.split(":", 1))
        return user_id if expires >= time.time() else None
    except (ValueError, TypeError, UnicodeDecodeError):
        return None


def require_user(request: Request) -> int:
    user_id = user_id_from_request(request)
    if user_id is None:
        raise HTTPException(status_code=401, detail="Inicia sesión para usar esta función.")
    return user_id
