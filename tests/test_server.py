"""Integration tests for MCP server tools."""

import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest


# We need to patch the DB_PATH before importing the server module
@pytest.fixture
def temp_db_path():
    """Create a temporary database path."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        yield f.name
        Path(f.name).unlink(missing_ok=True)


class ToolWrapper:
    """Wrapper to access FastMCP tool functions directly."""

    def __init__(self, module):
        self._module = module

    def __getattr__(self, name):
        tool = getattr(self._module, name)
        # FastMCP wraps functions in FunctionTool objects; get the underlying fn
        if hasattr(tool, "fn"):
            return tool.fn
        return tool


@pytest.fixture
def server_module(temp_db_path):
    """Import server module with patched database path."""
    with patch.dict(os.environ, {"MEMORY_STORE_DB": temp_db_path}):
        # Force reimport to pick up the new DB path
        import importlib

        import agent_memory_store.server as server_mod

        importlib.reload(server_mod)
        yield ToolWrapper(server_mod)


class TestListTools:
    """Tests for tool definitions."""

    def test_list_tools_returns_all_tools(self, server_module):
        """Test that all memory tools are defined."""
        # FastMCP exposes tools via the mcp.list_tools() method
        # Check the tool functions exist by calling them via ToolWrapper
        tool_names = {
            "memory_store",
            "memory_recall",
            "memory_forget",
            "memory_list",
            "memory_query",
            "memory_explore",
            "memory_search_weighted",
            "memory_aggregate",
        }
        for name in tool_names:
            assert hasattr(server_module._module, name), f"Missing tool: {name}"

    def test_memory_store_tool_schema(self, server_module):
        """Test memory_store tool has correct parameters."""
        import inspect

        # ToolWrapper returns the raw function, so we can inspect it directly
        sig = inspect.signature(server_module.memory_store)
        params = list(sig.parameters.keys())
        assert "key" in params
        assert "value" in params
        assert "namespace" in params
        assert "tags" in params
        assert "importance" in params

    def test_memory_recall_tool_schema(self, server_module):
        """Test memory_recall tool has correct parameters."""
        import inspect

        sig = inspect.signature(server_module.memory_recall)
        params = list(sig.parameters.keys())
        assert "key" in params
        assert "query" in params
        assert "namespace" in params
        assert "tags" in params

    def test_memory_forget_tool_schema(self, server_module):
        """Test memory_forget tool has correct parameters."""
        import inspect

        sig = inspect.signature(server_module.memory_forget)
        params = list(sig.parameters.keys())
        assert "key" in params

    def test_memory_list_tool_schema(self, server_module):
        """Test memory_list tool has correct parameters."""
        import inspect

        sig = inspect.signature(server_module.memory_list)
        params = list(sig.parameters.keys())
        assert "namespace" in params
        assert "tags" in params
        assert "limit" in params


class TestMemoryStoreTool:
    """Tests for memory_store tool."""

    def test_store_basic(self, server_module):
        """Test storing a basic memory."""
        result = server_module.memory_store(key="test-key", value="test-value")

        assert result["success"] is True
        assert "id" in result
        assert result["namespace"] == "global"

    def test_store_with_namespace(self, server_module):
        """Test storing with a custom namespace."""
        result = server_module.memory_store(
            key="test-key", value="test-value", namespace="project:myapp"
        )

        assert result["success"] is True
        assert result["namespace"] == "project:myapp"

    def test_store_with_tags(self, server_module):
        """Test storing with tags."""
        result = server_module.memory_store(
            key="test-key", value="test-value", tags=["tag1", "tag2"]
        )

        assert result["success"] is True

    def test_store_with_ttl(self, server_module):
        """Test storing with TTL."""
        result = server_module.memory_store(key="test-key", value="test-value", ttl_days=7)

        assert result["success"] is True


class TestMemoryRecallTool:
    """Tests for memory_recall tool."""

    def test_recall_by_key_found(self, server_module):
        """Test recalling an existing memory by key."""
        # First store something
        server_module.memory_store(key="recall-test", value="recall-value")

        result = server_module.memory_recall(key="recall-test")

        assert result["success"] is True
        assert result["memory"]["key"] == "recall-test"
        assert result["memory"]["value"] == "recall-value"

    def test_recall_by_key_not_found(self, server_module):
        """Test recalling a non-existent key."""
        result = server_module.memory_recall(key="nonexistent")

        assert result["success"] is False
        assert "not found" in result["message"].lower()

    def test_recall_by_query(self, server_module):
        """Test recalling by search query."""
        server_module.memory_store(key="search-test", value="searchable content here")

        result = server_module.memory_recall(query="searchable")

        assert result["success"] is True
        assert result["mode"] == "fts"
        assert result["count"] >= 1

    def test_recall_with_namespace_filter(self, server_module):
        """Test recalling with namespace filter."""
        server_module.memory_store(key="ns-test1", value="value1", namespace="ns1")
        server_module.memory_store(key="ns-test2", value="value2", namespace="ns2")

        result = server_module.memory_recall(query="value", namespace="ns1")

        assert result["success"] is True
        # All results should be from ns1
        for mem in result["memories"]:
            assert mem["namespace"] == "ns1"

    def test_recall_with_limit(self, server_module):
        """Test recalling with limit."""
        for i in range(5):
            server_module.memory_store(key=f"limit-test-{i}", value=f"value {i}")

        result = server_module.memory_recall(query="value", limit=2)

        assert result["success"] is True
        assert len(result["memories"]) <= 2

    def test_recall_no_key_or_query(self, server_module):
        """Test that recall requires key or query."""
        result = server_module.memory_recall()

        assert result["success"] is False
        assert "key or query" in result["message"].lower()

    def test_recall_empty_key(self, server_module):
        """Test that empty key behaves like no key."""
        result = server_module.memory_recall(key="")

        assert result["success"] is False


class TestMemoryForgetTool:
    """Tests for memory_forget tool."""

    def test_forget_existing(self, server_module):
        """Test forgetting an existing memory."""
        server_module.memory_store(key="forget-me", value="to be forgotten")

        result = server_module.memory_forget(key="forget-me")

        assert result["success"] is True
        assert "deleted" in result["message"].lower()

    def test_forget_nonexistent(self, server_module):
        """Test forgetting a non-existent memory."""
        result = server_module.memory_forget(key="never-existed")

        assert result["success"] is False
        assert "not found" in result["message"].lower()

    def test_forget_then_recall(self, server_module):
        """Test that forgotten memory can't be recalled."""
        server_module.memory_store(key="forget-recall-test", value="value")
        server_module.memory_forget(key="forget-recall-test")

        result = server_module.memory_recall(key="forget-recall-test")

        assert result["success"] is False


class TestMemoryListTool:
    """Tests for memory_list tool."""

    def test_list_all(self, server_module):
        """Test listing all memories."""
        server_module.memory_store(key="list-test-1", value="value1")
        server_module.memory_store(key="list-test-2", value="value2")

        result = server_module.memory_list()

        assert result["success"] is True
        assert result["count"] >= 2

    def test_list_with_namespace(self, server_module):
        """Test listing with namespace filter."""
        server_module.memory_store(key="list-ns1", value="val", namespace="list-ns")
        server_module.memory_store(key="list-ns2", value="val", namespace="other-ns")

        result = server_module.memory_list(namespace="list-ns")

        assert result["success"] is True
        for mem in result["memories"]:
            assert mem["namespace"] == "list-ns"

    def test_list_with_tags(self, server_module):
        """Test listing with tag filter."""
        server_module.memory_store(key="list-tag1", value="val", tags=["list-tag"])
        server_module.memory_store(key="list-tag2", value="val", tags=["other-tag"])

        result = server_module.memory_list(tags=["list-tag"])

        assert result["success"] is True
        for mem in result["memories"]:
            assert "list-tag" in mem["tags"]

    def test_list_with_since_days(self, server_module):
        """Test listing with since_days filter."""
        server_module.memory_store(key="recent-memory", value="recent")

        result = server_module.memory_list(since_days=1)

        assert result["success"] is True
        assert result["count"] >= 1

    def test_list_with_limit(self, server_module):
        """Test listing with limit."""
        for i in range(5):
            server_module.memory_store(key=f"limit-list-{i}", value=f"val{i}")

        result = server_module.memory_list(limit=3)

        assert result["success"] is True
        assert len(result["memories"]) <= 3

    def test_list_truncates_long_values(self, server_module):
        """Test that list truncates long values."""
        long_value = "x" * 200
        server_module.memory_store(key="long-value-test", value=long_value)

        result = server_module.memory_list()

        # Find our memory
        mem = next((m for m in result["memories"] if m["key"] == "long-value-test"), None)
        assert mem is not None
        assert len(mem["value"]) <= 103  # 100 + "..."

    def test_list_includes_metadata(self, server_module):
        """Test that list includes metadata."""
        server_module.memory_store(
            key="metadata-test", value="val", namespace="test-ns", tags=["test-tag"]
        )

        result = server_module.memory_list()

        mem = next((m for m in result["memories"] if m["key"] == "metadata-test"), None)
        assert mem is not None
        assert mem["namespace"] == "test-ns"
        assert "test-tag" in mem["tags"]
        assert "updated_at" in mem


class TestUnknownTool:
    """Tests for unknown tool handling."""

    def test_unknown_tool(self, server_module):
        """Test that FastMCP handles unknown tools."""
        # With FastMCP, unknown tools would raise an error at the MCP level
        # We can verify that only known tools exist
        assert not hasattr(server_module, "memory_unknown")


class TestIntegrationScenarios:
    """Integration tests for complex scenarios."""

    def test_full_lifecycle(self, server_module):
        """Test full memory lifecycle: store, recall, update, forget."""
        # Store
        store_result = server_module.memory_store(key="lifecycle-test", value="original")
        assert store_result["success"] is True

        # Recall
        recall_result = server_module.memory_recall(key="lifecycle-test")
        assert recall_result["success"] is True
        assert recall_result["memory"]["value"] == "original"

        # Update (store same key)
        update_result = server_module.memory_store(key="lifecycle-test", value="updated")
        assert update_result["success"] is True

        # Recall updated
        recall_updated = server_module.memory_recall(key="lifecycle-test")
        assert recall_updated["memory"]["value"] == "updated"

        # Forget
        forget_result = server_module.memory_forget(key="lifecycle-test")
        assert forget_result["success"] is True

        # Verify forgotten
        recall_forgotten = server_module.memory_recall(key="lifecycle-test")
        assert recall_forgotten["success"] is False

    def test_multi_namespace_filtering(self, server_module):
        """Test that namespace filtering works correctly."""
        # Keys are globally unique; storing same key updates the memory
        server_module.memory_store(key="ns1-key", value="ns1-val", namespace="ns1")
        server_module.memory_store(key="ns2-key", value="ns2-val", namespace="ns2")

        ns1_result = server_module.memory_list(namespace="ns1")
        ns2_result = server_module.memory_list(namespace="ns2")

        # Each namespace should only return its own memories
        ns1_keys = [m["key"] for m in ns1_result["memories"]]
        ns2_keys = [m["key"] for m in ns2_result["memories"]]

        assert "ns1-key" in ns1_keys
        assert "ns2-key" not in ns1_keys
        assert "ns2-key" in ns2_keys
        assert "ns1-key" not in ns2_keys

    def test_search_and_filter_combined(self, server_module):
        """Test combining search with filters."""
        server_module.memory_store(
            key="combo1",
            value="Python tutorial for beginners",
            namespace="tutorials",
            tags=["python"],
        )
        server_module.memory_store(
            key="combo2",
            value="Python advanced patterns",
            namespace="tutorials",
            tags=["python", "advanced"],
        )
        server_module.memory_store(
            key="combo3",
            value="JavaScript tutorial",
            namespace="tutorials",
            tags=["javascript"],
        )

        # Search for Python tutorials
        result = server_module.memory_recall(query="Python", namespace="tutorials")

        assert result["success"] is True
        assert result["count"] >= 2
        for mem in result["memories"]:
            assert "python" in mem["value"].lower()
            assert mem["namespace"] == "tutorials"


@pytest.mark.parametrize(
    ("tool", "param", "expected"),
    [
        ("memory_recall", "mode", {"fts", "semantic"}),
        (
            "memory_query",
            "order_by",
            {"created_at", "updated_at", "importance", "access_count", "key"},
        ),
        ("memory_aggregate", "group_by", {"namespace", "tag", "importance", "date"}),
    ],
)
async def test_tool_schemas_list_allowed_values(server_module, tool, param, expected):
    """Models see the valid options, and FastMCP rejects anything else."""
    tools = await server_module.mcp.get_tools()
    assert set(tools[tool].parameters["properties"][param]["enum"]) == expected


def test_list_since_zero_days_filters(server_module):
    server_module.memory_store(key="old", value="v")
    assert server_module.memory_list(since_days=0)["count"] == 0


async def test_runs_over_stdio(temp_db_path):
    from fastmcp import Client
    from fastmcp.client.transports import StdioTransport

    transport = StdioTransport(
        command=sys.executable,
        args=["-m", "agent_memory_store.server"],
        env={**os.environ, "MEMORY_STORE_DB": temp_db_path},
    )
    async with Client(transport) as client:
        assert "memory_store" in {tool.name for tool in await client.list_tools()}
