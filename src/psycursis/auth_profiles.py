"""Encrypted local auth profile store using pure-stdlib PBKDF2-HMAC-SHA256 + CTR + HMAC."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Any

from .storage import atomic_write_json

logger = logging.getLogger(__name__)

_SAFE_NAME = re.compile(r"[^a-zA-Z0-9._-]+")
_PBKDF2_ITERS = 120_000


def _clean_name(name: str) -> str:
    cleaned = _SAFE_NAME.sub("_", str(name or "default").strip()).strip("._")
    return cleaned[:64] or "default"


def _resolve_key(base_dir: Path, passphrase: str | None = None, passphrase_env: str = "PSYCURSIS_AUTH_KEY") -> bytes:
    secret = passphrase or os.environ.get(passphrase_env)
    if secret:
        return secret.encode("utf-8")
    base_dir.mkdir(parents=True, exist_ok=True)
    key_file = base_dir / ".key"
    if key_file.is_file():
        return base_dir.joinpath(".key").read_bytes()
    raw = os.urandom(32)
    key_file.write_bytes(raw)
    try:
        os.chmod(key_file, 0o600)
    except OSError as exc:
        logger.debug("chmod key file %s failed: %s", key_file, exc)
    return raw


def _ctr_xor(data: bytes, enc_key: bytes, nonce: bytes) -> bytes:
    out = bytearray(len(data))
    offset = 0
    counter = 0
    while offset < len(data):
        block = hashlib.sha256(enc_key + nonce + counter.to_bytes(8, "big")).digest()
        chunk_len = min(len(block), len(data) - offset)
        for i in range(chunk_len):
            out[offset + i] = data[offset + i] ^ block[i]
        offset += chunk_len
        counter += 1
    return bytes(out)


def _encrypt_payload(payload: bytes, master_key: bytes) -> dict[str, str]:
    salt = os.urandom(16)
    nonce = os.urandom(16)
    derived = hashlib.pbkdf2_hmac("sha256", master_key, salt, _PBKDF2_ITERS, dklen=64)
    enc_key, mac_key = derived[:32], derived[32:]
    ciphertext = _ctr_xor(payload, enc_key, nonce)
    tag = hmac.new(mac_key, salt + nonce + ciphertext, hashlib.sha256).digest()
    return {
        "kdf": "pbkdf2-sha256",
        "iters": str(_PBKDF2_ITERS),
        "salt": base64.b64encode(salt).decode("ascii"),
        "nonce": base64.b64encode(nonce).decode("ascii"),
        "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
        "tag": base64.b64encode(tag).decode("ascii"),
    }


def _decrypt_payload(envelope: dict[str, Any], master_key: bytes) -> bytes:
    salt = base64.b64decode(envelope["salt"])
    nonce = base64.b64decode(envelope["nonce"])
    ciphertext = base64.b64decode(envelope["ciphertext"])
    stored_tag = base64.b64decode(envelope["tag"])
    iters = int(envelope.get("iters") or _PBKDF2_ITERS)
    derived = hashlib.pbkdf2_hmac("sha256", master_key, salt, iters, dklen=64)
    enc_key, mac_key = derived[:32], derived[32:]
    expected_tag = hmac.new(mac_key, salt + nonce + ciphertext, hashlib.sha256).digest()
    if not hmac.compare_digest(stored_tag, expected_tag):
        raise ValueError("Auth profile integrity check failed (wrong key or tampered file)")
    return _ctr_xor(ciphertext, enc_key, nonce)


class AuthProfileStore:
    """Stores encrypted browser cookies & storage state; never leaks raw secrets in summaries."""

    def __init__(self, base_dir: Path | None = None) -> None:
        self.base_dir = Path(base_dir) if base_dir is not None else (Path.home() / ".psycursis" / "auth_profiles")

    def _profile_path(self, name: str) -> Path:
        return self.base_dir / f"{_clean_name(name)}.enc.json"

    def save_profile(
        self,
        name: str,
        session_state: dict[str, Any],
        *,
        passphrase: str | None = None,
    ) -> dict[str, Any]:
        clean = _clean_name(name)
        key = _resolve_key(self.base_dir, passphrase=passphrase)
        raw = json.dumps(session_state).encode("utf-8")
        enc = _encrypt_payload(raw, key)
        raw_cookies = session_state.get("cookies")
        cookies: list[Any] = raw_cookies if isinstance(raw_cookies, list) else []
        raw_ls = session_state.get("local_storage")
        ls: dict[str, Any] = raw_ls if isinstance(raw_ls, dict) else {}
        raw_ss = session_state.get("session_storage")
        ss: dict[str, Any] = raw_ss if isinstance(raw_ss, dict) else {}
        doc = {
            "schema_version": 1,
            "profile_name": clean,
            "origin": str(session_state.get("origin") or ""),
            "cookie_count": len(cookies),
            "storage_keys": sorted(list(ls.keys()) + list(ss.keys()))[:40],
            "updated_at": round(time.time(), 2),
            "envelope": enc,
        }
        path = self._profile_path(clean)
        atomic_write_json(path, doc)
        try:
            os.chmod(path, 0o600)
        except OSError as exc:
            logger.debug("chmod auth profile %s failed: %s", path, exc)
        return {
            "ok": True,
            "profile_name": clean,
            "origin": doc["origin"],
            "cookie_count": doc["cookie_count"],
            "storage_keys": doc["storage_keys"],
            "encrypted": True,
        }

    def load_profile(self, name: str, *, passphrase: str | None = None) -> dict[str, Any]:
        clean = _clean_name(name)
        path = self._profile_path(clean)
        if not path.is_file():
            raise FileNotFoundError(f"Auth profile not found: {clean!r}")
        doc = json.loads(path.read_text(encoding="utf-8"))
        key = _resolve_key(self.base_dir, passphrase=passphrase)
        plain = _decrypt_payload(doc["envelope"], key)
        data = json.loads(plain.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Corrupted auth profile payload")
        return data

    def list_profiles(self) -> list[dict[str, Any]]:
        if not self.base_dir.is_dir():
            return []
        out: list[dict[str, Any]] = []
        for path in sorted(self.base_dir.glob("*.enc.json")):
            try:
                doc = json.loads(path.read_text(encoding="utf-8"))
                out.append(
                    {
                        "profile_name": doc.get("profile_name") or path.stem,
                        "origin": doc.get("origin") or "",
                        "cookie_count": int(doc.get("cookie_count") or 0),
                        "storage_keys": list(doc.get("storage_keys") or []),
                        "encrypted": True,
                    }
                )
            except (OSError, json.JSONDecodeError, ValueError, TypeError, AttributeError) as exc:
                logger.debug("Skipping unreadable auth profile %s: %s", path, exc)
                continue
        return out

    def delete_profile(self, name: str) -> bool:
        path = self._profile_path(name)
        if not path.is_file():
            return False
        path.unlink()
        return True
