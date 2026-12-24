import os
import hmac
import json
import time
import base64
import hashlib
import secrets
import tempfile
from pathlib import Path
from dataclasses import dataclass

import nonebot_plugin_localstore as localstore
from fastapi import Depends, HTTPException, status
from nonebot import logger
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from ..config import get_config

_bearer_scheme = HTTPBearer(auto_error=False)


@dataclass
class WebCredentials:
    username: str
    password: str
    secret_key: str


_cached_creds: WebCredentials | None = None


def _credentials_file() -> Path:
    data_dir = localstore.get_plugin_data_dir()
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir / "web_credentials.json"


def reset_credentials_cache() -> None:
    global _cached_creds
    _cached_creds = None


def ensure_credentials() -> WebCredentials:
    global _cached_creds
    cfg = get_config()
    if cfg.gm_web_admin_password and cfg.gm_web_secret_key:
        _cached_creds = WebCredentials(
            username=cfg.gm_web_admin_username,
            password=cfg.gm_web_admin_password,
            secret_key=cfg.gm_web_secret_key,
        )
        return _cached_creds

    if _cached_creds is not None and not cfg.gm_web_admin_password:
        return _cached_creds

    cred_path = _credentials_file()
    stored: dict[str, str] = {}
    if cred_path.exists():
        try:
            stored = json.loads(cred_path.read_text(encoding="utf-8"))
        except Exception:
            stored = {}

    generated_password = False
    password = cfg.gm_web_admin_password or stored.get("password") or ""
    if not password:
        password = secrets.token_urlsafe(12)
        generated_password = True

    secret_key = cfg.gm_web_secret_key or stored.get("secret_key") or ""
    if not secret_key:
        secret_key = secrets.token_urlsafe(32)

    if not cfg.gm_web_admin_password or not cfg.gm_web_secret_key:
        tmp_path: Path | None = None
        try:
            payload = json.dumps(
                {
                    "username": cfg.gm_web_admin_username,
                    "password": password,
                    "secret_key": secret_key,
                },
                ensure_ascii=False,
                indent=2,
            )
            fd, raw_tmp = tempfile.mkstemp(
                dir=cred_path.parent,
                prefix=".web_credentials.",
                suffix=".tmp",
            )
            tmp_path = Path(raw_tmp)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(payload)
            try:
                os.replace(tmp_path, cred_path)
            except PermissionError:
                # Windows 上另一进程并发读取/替换目标文件时安全回退读取已有凭据
                if cred_path.exists():
                    stored_existing = json.loads(cred_path.read_text(encoding="utf-8"))
                    password = (
                        cfg.gm_web_admin_password
                        or stored_existing.get("password")
                        or password
                    )
                    secret_key = (
                        cfg.gm_web_secret_key
                        or stored_existing.get("secret_key")
                        or secret_key
                    )
                    generated_password = False
        except Exception as exc:
            logger.warning(f"保存 Web 凭据文件失败: {exc}")
        finally:
            if tmp_path is not None and tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass

    if generated_password:
        logger.warning(
            f"[GroupManagement Web] 已自动生成初始管理员凭据 | "
            f"用户名: {cfg.gm_web_admin_username} | 密码: {password} | "
            f"已持久化至: {cred_path}"
        )

    _cached_creds = WebCredentials(
        username=cfg.gm_web_admin_username,
        password=password,
        secret_key=secret_key,
    )
    return _cached_creds


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    pad = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + pad)


def create_access_token(
    username: str, expire_hours: int | None = None
) -> tuple[str, int]:
    creds = ensure_credentials()
    hours = (
        expire_hours
        if expire_hours is not None
        else get_config().gm_web_token_expire_hours
    )
    exp = int(time.time()) + hours * 3600
    payload = json.dumps({"sub": username, "exp": exp}, separators=(",", ":")).encode(
        "utf-8"
    )
    payload_b64 = _b64url_encode(payload)
    sig = hmac.new(
        creds.secret_key.encode("utf-8"),
        payload_b64.encode("ascii"),
        hashlib.sha256,
    ).digest()
    token = f"{payload_b64}.{_b64url_encode(sig)}"
    return token, exp


def verify_token(token: str) -> dict | None:
    if not token or "." not in token:
        return None
    parts = token.split(".", 1)
    if len(parts) != 2:
        return None
    payload_b64, sig_b64 = parts
    creds = ensure_credentials()
    expected_sig = _b64url_encode(
        hmac.new(
            creds.secret_key.encode("utf-8"),
            payload_b64.encode("ascii"),
            hashlib.sha256,
        ).digest()
    )
    if not hmac.compare_digest(sig_b64, expected_sig):
        return None
    try:
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
    except Exception:
        return None
    if int(payload.get("exp", 0)) < int(time.time()):
        return None
    return payload


def verify_password(username: str, password: str) -> bool:
    creds = ensure_credentials()
    return hmac.compare_digest(username, creds.username) and hmac.compare_digest(
        password, creds.password
    )


async def require_admin(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
) -> str:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid authentication token",
        )
    payload = verify_token(credentials.credentials)
    if payload is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token expired or invalid",
        )
    return str(payload.get("sub", "admin"))
