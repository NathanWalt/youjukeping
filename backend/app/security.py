"""Client ownership identity middleware and pre-spool request body size guard."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
from fastapi import Request

OWNER_COOKIE_NAME = "yjk_owner"
OWNER_HEADER_NAME = "x-youjukeping-owner"
TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{16,128}$")


class _PayloadTooLargeAbort(Exception):
    """Internal signal raised when streamed upload chunks exceed max_envelope_bytes."""


def hash_owner_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def extract_or_mint_owner(headers: list[tuple[bytes, bytes]]) -> tuple[str, str | None]:
    """Return (owner_hash, newly_minted_cookie_token_or_None) from raw ASGI headers."""
    header_token = ""
    cookie_parts: list[str] = []
    for raw_key, raw_val in headers:
        key = raw_key.decode("latin-1").lower()
        if key == OWNER_HEADER_NAME and not header_token:
            header_token = raw_val.decode("latin-1").strip()
        elif key == "cookie":
            cookie_parts.append(raw_val.decode("latin-1"))

    if header_token and TOKEN_RE.fullmatch(header_token):
        return hash_owner_token(header_token), None

    if cookie_parts:
        for part in "; ".join(cookie_parts).split(";"):
            if "=" not in part:
                continue
            k, v = part.split("=", 1)
            k = k.strip()
            v = v.strip()
            if k == OWNER_COOKIE_NAME and TOKEN_RE.fullmatch(v):
                return hash_owner_token(v), None

    minted = secrets.token_urlsafe(32)
    return hash_owner_token(minted), minted


def get_request_owner_hash(request: Request) -> str:
    owner_hash = getattr(request.state, "owner_hash", None)
    if isinstance(owner_hash, str) and owner_hash:
        return owner_hash
    raw_headers = [(k.encode("latin-1"), v.encode("latin-1")) for k, v in request.headers.items()]
    computed, _ = extract_or_mint_owner(raw_headers)
    return computed


class SecurityAndBodyLimitASGIMiddleware:
    """ASGI middleware enforcing pre-spool upload byte limits (with or without Content-Length)
    and minting per-client HttpOnly ownership cookies.
    """

    def __init__(
        self,
        app,
        *,
        max_upload_bytes: int,
        multipart_overhead_bytes: int = 256 * 1024,
    ) -> None:
        self.app = app
        self.max_upload_bytes = max_upload_bytes
        self.max_envelope_bytes = max_upload_bytes + multipart_overhead_bytes

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers: list[tuple[bytes, bytes]] = list(scope.get("headers") or [])
        owner_hash, minted_token = extract_or_mint_owner(headers)
        scope.setdefault("state", {})["owner_hash"] = owner_hash

        path = scope.get("path") or ""
        method = (scope.get("method") or "").upper()
        enforce_upload_cap = method == "POST" and path.rstrip("/") == "/api/v1/sessions/upload"

        too_large_triggered = False
        response_started = False

        async def send_with_cookie(message, *, allow_413: bool = False) -> None:
            nonlocal response_started
            if too_large_triggered and not allow_413:
                # Suppress inner ServerErrorMiddleware 500 frames when aborting with 413
                return
            if message["type"] == "http.response.start":
                response_started = True
                if minted_token is not None:
                    out_headers = list(message.get("headers") or [])
                    cookie_val = (
                        f"{OWNER_COOKIE_NAME}={minted_token}; HttpOnly; SameSite=Lax; Path=/"
                    ).encode("latin-1")
                    out_headers.append((b"set-cookie", cookie_val))
                    message = {**message, "headers": out_headers}
            await send(message)

        if not enforce_upload_cap:
            await self.app(scope, receive, send_with_cookie)
            return

        for raw_key, raw_val in headers:
            if raw_key.decode("latin-1").lower() == "content-length":
                try:
                    declared_len = int(raw_val.decode("latin-1").strip())
                except ValueError:
                    declared_len = 0
                if declared_len > self.max_envelope_bytes:
                    too_large_triggered = True
                    await self._send_413(send_with_cookie)
                    return

        seen_bytes = 0

        async def bounded_receive():
            nonlocal seen_bytes, too_large_triggered
            message = await receive()
            if message["type"] == "http.request":
                body = message.get("body") or b""
                seen_bytes += len(body)
                if seen_bytes > self.max_envelope_bytes:
                    too_large_triggered = True
                    raise _PayloadTooLargeAbort()
            return message

        try:
            await self.app(scope, bounded_receive, send_with_cookie)
        except _PayloadTooLargeAbort:
            if not response_started:
                await self._send_413(send_with_cookie)
            return

        if too_large_triggered and not response_started:
            await self._send_413(send_with_cookie)

    async def _send_413(self, send_fn) -> None:
        mb = max(1, self.max_upload_bytes // (1024 * 1024))
        detail = (
            f"上传请求体超过大小限制（最大允许约 {mb} MB，上限 {self.max_upload_bytes} 字节）。"
        )
        payload = json.dumps({"detail": detail, "message": detail}, ensure_ascii=False).encode(
            "utf-8"
        )
        await send_fn(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/json; charset=utf-8"),
                    (b"content-length", str(len(payload)).encode("ascii")),
                ],
            },
            allow_413=True,
        )
        await send_fn(
            {"type": "http.response.body", "body": payload, "more_body": False},
            allow_413=True,
        )
