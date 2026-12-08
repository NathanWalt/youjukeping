"""Same-origin ASGI gateway for local browser demos (`scripts/start_demo.sh`).

Serves both `/api/*` (via the backend upstream) and `/*` (via the Next.js frontend upstream)
under a single origin so browser `fetch("/api/v1/...")` requests natively share `SameSite=Lax`
`HttpOnly` ownership cookies without cross-site `localhost` vs `127.0.0.1` mismatches.
"""

from __future__ import annotations

import os
from typing import AsyncIterator

import httpx
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import Response, StreamingResponse
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocket, WebSocketDisconnect
import websockets

HOP_BY_HOP_HEADERS = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailers",
        "transfer-encoding",
        "upgrade",
        "content-length",
    }
)


def create_dev_proxy_app(
    *,
    backend_upstream: str | None = None,
    frontend_upstream: str | None = None,
) -> Starlette:
    backend_base = (
        backend_upstream or os.environ.get("YJK_BACKEND_UPSTREAM") or "http://127.0.0.1:8000"
    ).rstrip("/")
    frontend_base = (
        frontend_upstream or os.environ.get("YJK_FRONTEND_UPSTREAM") or "http://127.0.0.1:3001"
    ).rstrip("/")

    def _select_base(path: str) -> str:
        if path == "/api" or path.startswith("/api/"):
            return backend_base
        return frontend_base

    async def _proxy_http(request: Request) -> Response:
        path = request.url.path
        query = request.url.query
        target_url = f"{_select_base(path)}{path}"
        if query:
            target_url = f"{target_url}?{query}"

        forward_headers: list[tuple[str, str]] = []
        for k, v in request.headers.raw:
            name = k.decode("latin-1")
            if name.lower() in HOP_BY_HOP_HEADERS or name.lower() == "host":
                continue
            forward_headers.append((name, v.decode("latin-1")))

        async def _req_body() -> AsyncIterator[bytes]:
            async for chunk in request.stream():
                yield chunk

        client = httpx.AsyncClient(timeout=httpx.Timeout(180.0, connect=10.0), follow_redirects=False)
        try:
            upstream_req = client.build_request(
                method=request.method,
                url=target_url,
                headers=forward_headers,
                content=_req_body(),
            )
            upstream_resp = await client.send(upstream_req, stream=True)
        except Exception:
            await client.aclose()
            return Response("Upstream service unavailable.", status_code=502)

        resp_headers: list[tuple[bytes, bytes]] = []
        for raw_k, raw_v in upstream_resp.headers.raw:
            if raw_k.decode("latin-1").lower() in HOP_BY_HOP_HEADERS:
                continue
            resp_headers.append((raw_k, raw_v))

        async def _stream_body() -> AsyncIterator[bytes]:
            try:
                async for chunk in upstream_resp.aiter_raw():
                    yield chunk
            finally:
                await upstream_resp.aclose()
                await client.aclose()

        response = StreamingResponse(
            _stream_body(),
            status_code=upstream_resp.status_code,
        )
        response.raw_headers = resp_headers
        return response

    async def _proxy_ws(ws: WebSocket) -> None:
        path = ws.url.path
        query = ws.url.query
        base = _select_base(path)
        ws_base = "wss://" + base[8:] if base.startswith("https://") else "ws://" + base.removeprefix("http://")
        target = f"{ws_base}{path}" + (f"?{query}" if query else "")
        await ws.accept()
        try:
            async with websockets.connect(target) as upstream:
                import asyncio

                async def _client_to_upstream() -> None:
                    try:
                        while True:
                            msg = await ws.receive()
                            if msg.get("type") == "websocket.disconnect":
                                break
                            if msg.get("text") is not None:
                                await upstream.send(msg["text"])
                            elif msg.get("bytes") is not None:
                                await upstream.send(msg["bytes"])
                    except WebSocketDisconnect:
                        pass

                async def _upstream_to_client() -> None:
                    async for data in upstream:
                        if isinstance(data, bytes):
                            await ws.send_bytes(data)
                        else:
                            await ws.send_text(data)

                done, pending = await asyncio.wait(
                    [
                        asyncio.create_task(_client_to_upstream()),
                        asyncio.create_task(_upstream_to_client()),
                    ],
                    return_when=asyncio.FIRST_COMPLETED,
                )
                for task in pending:
                    task.cancel()
                for task in done:
                    task.exception() if not task.cancelled() else None
        except Exception:
            await ws.close()

    all_methods = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"]
    return Starlette(
        routes=[
            WebSocketRoute("/", _proxy_ws),
            WebSocketRoute("/{path:path}", _proxy_ws),
            Route("/", _proxy_http, methods=all_methods),
            Route("/{path:path}", _proxy_http, methods=all_methods),
        ]
    )


app = create_dev_proxy_app()
