from __future__ import annotations

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from ..mcp_server import McpServerService
from ..oauth_server import McpOAuthManager
from ..security import get_client_ip


def create_mcp_router(mcp_service: McpServerService, oauth: McpOAuthManager) -> APIRouter:
    router = APIRouter(tags=["mcp"])

    def _unauthorized_response(description: str = "Authentication required") -> JSONResponse:
        headers = {
            "WWW-Authenticate": oauth.challenge_401(error="invalid_token", description=description)
            if oauth.is_enabled()
            else 'Bearer realm="EasyMail MCP"',
            "Cache-Control": "no-store",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Expose-Headers": "WWW-Authenticate, MCP-Protocol-Version",
        }
        return JSONResponse(
            status_code=401,
            content={"error": "invalid_token", "error_description": description},
            headers=headers,
        )

    @router.options("/mcp")
    def mcp_options():
        return Response(
            status_code=204,
            headers={
                "Access-Control-Allow-Origin": "*",
                "Access-Control-Allow-Methods": "GET, POST, DELETE, OPTIONS",
                "Access-Control-Allow-Headers": "Authorization, Content-Type, Accept, MCP-Protocol-Version, Mcp-Session-Id",
                "Access-Control-Expose-Headers": "WWW-Authenticate, MCP-Protocol-Version",
            },
        )

    @router.get("/mcp")
    def mcp_get(request: Request):
        ctx = mcp_service.authenticate(request, get_client_ip(request))
        if not ctx:
            return _unauthorized_response("Missing or invalid bearer token")
        # Stateless Streamable HTTP server: GET SSE stream is not offered; clients use POST
        return Response(
            status_code=405,
            headers={
                "Allow": "POST, DELETE, OPTIONS",
                "Access-Control-Allow-Origin": "*",
            },
        )

    @router.delete("/mcp")
    def mcp_delete(request: Request):
        ctx = mcp_service.authenticate(request, get_client_ip(request))
        if not ctx:
            return _unauthorized_response("Missing or invalid bearer token")
        return Response(status_code=200, headers={"Access-Control-Allow-Origin": "*"})

    @router.post("/mcp")
    async def mcp_post(request: Request):
        ctx = mcp_service.authenticate(request, get_client_ip(request))
        if not ctx:
            return _unauthorized_response("Missing or invalid bearer token")

        try:
            body = await request.json()
        except Exception:
            return JSONResponse(
                status_code=400,
                content={
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": "Parse error: invalid JSON"},
                },
                headers={"Access-Control-Allow-Origin": "*"},
            )

        base_headers = {
            "Cache-Control": "no-store",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Expose-Headers": "WWW-Authenticate, MCP-Protocol-Version",
        }

        if isinstance(body, list):
            if not body:
                return JSONResponse(
                    status_code=400,
                    content={"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Empty batch"}},
                    headers=base_headers,
                )
            responses = []
            for item in body:
                status_code, resp_obj, extra = await mcp_service.handle_jsonrpc(item, ctx)
                if status_code == 403:
                    return JSONResponse(status_code=403, content=resp_obj, headers={**base_headers, **extra})
                if resp_obj is not None:
                    responses.append(resp_obj)
            if not responses:
                return Response(status_code=202, headers=base_headers)
            return JSONResponse(status_code=200, content=responses, headers=base_headers)

        status_code, resp_obj, extra = await mcp_service.handle_jsonrpc(body, ctx)
        headers = {**base_headers, **extra}
        if status_code == 202 or resp_obj is None:
            return Response(status_code=202, headers=headers)
        return JSONResponse(status_code=status_code, content=resp_obj, headers=headers)

    return router
