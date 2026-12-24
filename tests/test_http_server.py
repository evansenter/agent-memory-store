"""Tests for the HTTP app: host checking, auth and the MCP endpoint."""

import importlib
import os
from unittest.mock import patch

import pytest
from starlette.testclient import TestClient

INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "0"},
    },
}
HEADERS = {"Accept": "application/json, text/event-stream"}


@pytest.fixture
def app(tmp_path):
    with patch.dict(os.environ, {"MEMORY_STORE_DB": str(tmp_path / "test.db")}):
        os.environ.pop("AUTH_DISABLED", None)
        os.environ.pop("ALLOWED_HOSTS", None)
        import agent_memory_store.server as server_mod

        importlib.reload(server_mod)
        import agent_memory_store.http_server as http_mod

        yield importlib.reload(http_mod).app


def _client(app, host="localhost:8083", ip="127.0.0.1"):
    return TestClient(app, base_url=f"http://{host}", client=(ip, 5000))


@pytest.mark.parametrize("host", ["localhost:8083", "127.0.0.1:8083", "box.tail1234.ts.net"])
def test_known_hosts_reach_mcp(app, host):
    with _client(app, host) as client:
        response = client.post("/mcp", json=INITIALIZE, headers=HEADERS)
    assert response.status_code == 200
    assert "agent-memory-store" in response.text


def test_rebound_host_is_rejected(app):
    """A page whose domain points at 127.0.0.1 must not reach the tools."""
    with _client(app, "evil.example:8083") as client:
        assert client.post("/mcp", json=INITIALIZE, headers=HEADERS).status_code == 400


def test_remote_client_needs_tailscale_identity(app):
    with _client(app, ip="100.64.0.9") as client:
        assert client.get("/health").status_code == 401
        identity = {"Tailscale-User-Login": "someone"}
        assert client.get("/health", headers=identity).status_code == 200


def test_requests_need_no_session(app):
    """Clients must survive a server restart, so an old session ID is harmless."""
    request = {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}
    with _client(app) as client:
        response = client.post("/mcp", json=request, headers={**HEADERS, "Mcp-Session-Id": "old"})
    assert response.status_code == 200
    assert "memory_store" in response.text
