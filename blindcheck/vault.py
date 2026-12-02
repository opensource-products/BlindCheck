"""Step 19: the hidden test vault.

Tests are encrypted with Fernet (AES-128-CBC + HMAC) before they touch storage and
live outside the customer's repository. Runners fetch them with a short-lived,
signed token scoped to one verification.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from pathlib import Path
from typing import Protocol

from cryptography.fernet import Fernet, InvalidToken

from .config import Settings, get_settings
from .schemas import GeneratedSuite


class VaultError(RuntimeError):
    pass


class BlobStore(Protocol):
    def put(self, key: str, data: bytes) -> None: ...
    def get(self, key: str) -> bytes: ...
    def delete(self, key: str) -> None: ...


class LocalBlobStore:
    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        safe = hashlib.sha256(key.encode()).hexdigest()
        return self.root / f"{safe}.bin"

    def put(self, key, data):
        self._path(key).write_bytes(data)

    def get(self, key):
        p = self._path(key)
        if not p.exists():
            raise VaultError(f"no vault entry for {key}")
        return p.read_bytes()

    def delete(self, key):
        self._path(key).unlink(missing_ok=True)


class S3BlobStore:  # pragma: no cover - needs AWS
    """Production store. Requires boto3 and an encrypted bucket."""

    def __init__(self, bucket: str, prefix: str = "vault/"):
        import boto3  # type: ignore[import-not-found]

        self.s3 = boto3.client("s3")
        self.bucket, self.prefix = bucket, prefix

    def put(self, key, data):
        self.s3.put_object(Bucket=self.bucket, Key=self.prefix + key, Body=data, ServerSideEncryption="aws:kms")

    def get(self, key):
        return self.s3.get_object(Bucket=self.bucket, Key=self.prefix + key)["Body"].read()

    def delete(self, key):
        self.s3.delete_object(Bucket=self.bucket, Key=self.prefix + key)


def _derive_key(settings: Settings) -> bytes:
    if settings.vault_key:
        return settings.vault_key.encode()
    # Dev fallback: derive from the token secret so local runs are reproducible.
    digest = hashlib.sha256(("vault:" + settings.token_secret).encode()).digest()
    return base64.urlsafe_b64encode(digest)


class Vault:
    def __init__(self, store: BlobStore | None = None, settings: Settings | None = None):
        self.settings = settings or get_settings()
        self.store = store or LocalBlobStore(self.settings.vault_dir)
        self.fernet = Fernet(_derive_key(self.settings))

    @staticmethod
    def key_for(repo: str, pr: int, iface_hash: str) -> str:
        return f"{repo}/pr-{pr}/{iface_hash}"

    def put_suite(self, key: str, suite: GeneratedSuite) -> None:
        self.store.put(key, self.fernet.encrypt(suite.model_dump_json().encode()))

    def get_suite(self, key: str) -> GeneratedSuite:
        try:
            raw = self.fernet.decrypt(self.store.get(key))
        except InvalidToken as exc:
            raise VaultError("vault entry failed integrity check") from exc
        return GeneratedSuite.model_validate_json(raw)

    def delete(self, key: str) -> None:
        self.store.delete(key)


# --------------------------------------------------------------------------- short-lived tokens


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def issue_token(claims: dict, settings: Settings | None = None, ttl_s: int | None = None) -> str:
    settings = settings or get_settings()
    body = dict(claims, exp=int(time.time()) + (ttl_s or settings.token_ttl_s))
    payload = _b64(json.dumps(body, sort_keys=True).encode())
    sig = _b64(hmac.new(settings.token_secret.encode(), payload.encode(), hashlib.sha256).digest())
    return f"{payload}.{sig}"


def verify_token(token: str, settings: Settings | None = None) -> dict:
    settings = settings or get_settings()
    try:
        payload, sig = token.split(".", 1)
    except ValueError as exc:
        raise VaultError("malformed token") from exc
    expected = _b64(hmac.new(settings.token_secret.encode(), payload.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(sig.encode("utf-8", "replace"), expected.encode()):
        raise VaultError("bad token signature")
    try:
        claims = json.loads(_unb64(payload))
    except ValueError as exc:
        raise VaultError("malformed token") from exc
    if claims.get("exp", 0) < time.time():
        raise VaultError("token expired")
    return claims
