"""HTTP MCP server wrapper for agent-memory-store."""

import os

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from .server import mcp, storage


class TailscaleAuthMiddleware:
    """Require Tailscale identity for non-localhost connections."""

    TAILSCALE_USER_HEADER = b"tailscale-user-login"
    TRUSTED_IPS = ("127.0.0.1", "::1", "localhost")

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # Trust localhost
        client_ip = scope.get("client", ("", 0))[0]
        if client_ip in self.TRUSTED_IPS:
            await self.app(scope, receive, send)
            return

        headers = dict(scope.get("headers", []))
        if not headers.get(self.TAILSCALE_USER_HEADER):
            response = JSONResponse(
                {"error": "Unauthorized", "message": "Tailscale identity required"},
                status_code=401,
            )
            await response(scope, receive, send)
            return

        await self.app(scope, receive, send)


async def health(request: Request) -> JSONResponse:
    """Health check endpoint."""
    count = len(storage.list_memories(limit=1000))
    return JSONResponse(
        {
            "status": "healthy",
            "service": "agent-memory-store",
            "memories_count": count,
        }
    )


def _is_auth_disabled() -> bool:
    """Check if auth is explicitly disabled (only truthy values like 1, true, yes)."""
    val = os.environ.get("AUTH_DISABLED", "").lower()
    return val in ("1", "true", "yes")


# Loopback clients skip auth, so check Host too: otherwise a web page could point its
# own domain at 127.0.0.1 (DNS rebinding) and call the tools from the user's browser.
ALLOWED_HOSTS = [
    h.strip()
    for h in os.environ.get("ALLOWED_HOSTS", "localhost,127.0.0.1,*.ts.net").split(",")
    if h.strip()
]

# Stateless: the tools keep no session state, so restarts don't break open clients
# and abandoned sessions don't pile up.
fastmcp_app = mcp.http_app(stateless_http=True)

middleware = [Middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)]
if not _is_auth_disabled():
    middleware.append(Middleware(TailscaleAuthMiddleware))

app = Starlette(
    routes=[Route("/health", health, methods=["GET"]), *fastmcp_app.routes],
    middleware=middleware,
    lifespan=fastmcp_app.router.lifespan_context,
)
