"""MCP server for agent-memory-store."""

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

from fastmcp import FastMCP

from .storage import MemoryStorage, QueryFilters

# Initialize storage
DB_PATH = os.environ.get(
    "MEMORY_STORE_DB", Path.home() / ".claude" / "contrib" / "agent-memory-store" / "memories.db"
)
Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
storage = MemoryStorage(DB_PATH)

# Create server
mcp = FastMCP("agent-memory-store")


@mcp.resource("agent-memory-store://guide", description="Usage guide and API reference")
def usage_guide() -> str:
    """Return the usage guide from external markdown file."""
    guide_path = Path(__file__).parent / "guide.md"
    try:
        return guide_path.read_text()
    except FileNotFoundError:
        return "# Agent Memory Store\n\nGuide file not found."


@mcp.tool()
def memory_store(
    key: str,
    value: str,
    namespace: str = "global",
    tags: list[str] | None = None,
    ttl_days: int | None = None,
    importance: int = 5,
) -> dict:
    """Store a memory with a key, value, and optional tags/namespace.

    Args:
        key: Unique identifier for this memory
        value: The content to remember
        namespace: Scope: 'global', 'project:name', or 'session:id'
        tags: Tags for categorization
        ttl_days: Days until memory expires (optional)
        importance: Importance (1-10, default 5)
    """
    memory = storage.store(
        key=key,
        value=value,
        namespace=namespace,
        tags=tags,
        ttl_days=ttl_days,
        importance=importance,
    )
    return {
        "success": True,
        "message": f"Stored memory: {memory.key}",
        "id": memory.id,
        "namespace": memory.namespace,
    }


@mcp.tool()
def memory_recall(
    key: str | None = None,
    query: str | None = None,
    mode: Literal["fts", "semantic"] = "fts",
    namespace: str | None = None,
    tags: list[str] | None = None,
    limit: int = 10,
) -> dict:
    """Retrieve memories by key or search query.

    Args:
        key: Exact key to retrieve
        query: Search query (full-text or semantic)
        mode: Search mode: 'fts' or 'semantic' (vector similarity)
        namespace: Filter by namespace
        tags: Filter by tags
        limit: Maximum results to return
    """
    if key:
        memory = storage.recall_by_key(key)
        if memory:
            return {
                "success": True,
                "memory": {
                    "key": memory.key,
                    "value": memory.value,
                    "namespace": memory.namespace,
                    "tags": memory.tags,
                    "created_at": memory.created_at.isoformat(),
                },
            }
        return {"success": False, "message": "Memory not found"}

    if query:
        if mode == "semantic":
            results = storage.search_semantic(
                query=query,
                namespace=namespace,
                tags=tags,
                limit=limit,
            )
            return {
                "success": True,
                "mode": "semantic" if storage.semantic_available else "fts_fallback",
                "count": len(results),
                "memories": [
                    {
                        "key": m.key,
                        "value": m.value,
                        "namespace": m.namespace,
                        "tags": m.tags,
                        "score": round(score, 4),
                    }
                    for m, score in results
                ],
            }
        else:
            memories = storage.search(
                query=query,
                namespace=namespace,
                tags=tags,
                limit=limit,
            )
            return {
                "success": True,
                "mode": "fts",
                "count": len(memories),
                "memories": [
                    {
                        "key": m.key,
                        "value": m.value,
                        "namespace": m.namespace,
                        "tags": m.tags,
                    }
                    for m in memories
                ],
            }

    return {"success": False, "message": "Provide key or query"}


@mcp.tool()
def memory_forget(key: str) -> dict:
    """Delete a memory by key.

    Args:
        key: Key of memory to delete
    """
    deleted = storage.forget(key)
    return {
        "success": deleted,
        "message": f"{'Deleted' if deleted else 'Not found'}: {key}",
    }


@mcp.tool()
def memory_list(
    namespace: str | None = None,
    tags: list[str] | None = None,
    since_days: int | None = None,
    limit: int = 20,
) -> dict:
    """List memories with optional filters.

    Args:
        namespace: Filter by namespace
        tags: Filter by tags
        since_days: Only memories from last N days
        limit: Maximum results
    """
    since = None
    if since_days is not None:
        since = datetime.now(UTC) - timedelta(days=since_days)

    memories = storage.list_memories(
        namespace=namespace,
        tags=tags,
        since=since,
        limit=limit,
    )
    return {
        "success": True,
        "count": len(memories),
        "memories": [
            {
                "key": m.key,
                "value": m.value[:100] + "..." if len(m.value) > 100 else m.value,
                "namespace": m.namespace,
                "tags": m.tags,
                "updated_at": m.updated_at.isoformat(),
            }
            for m in memories
        ],
    }


@mcp.tool()
def memory_query(
    key_pattern: str | None = None,
    value_pattern: str | None = None,
    text_contains: str | None = None,
    namespace: str | None = None,
    tags: list[str] | None = None,
    has_all_tags: list[str] | None = None,
    min_importance: int | None = None,
    max_importance: int | None = None,
    created_after: str | None = None,
    created_before: str | None = None,
    updated_after: str | None = None,
    min_access_count: int | None = None,
    never_accessed: bool = False,
    order_by: Literal[
        "updated_at", "created_at", "importance", "access_count", "key"
    ] = "updated_at",
    order_desc: bool = True,
    limit: int = 50,
    offset: int = 0,
) -> dict:
    """Execute structured queries with symbolic filters (regex, dates, importance).

    Args:
        key_pattern: Regex pattern to match memory keys
        value_pattern: Regex pattern to match memory values
        text_contains: Substring to find in key or value
        namespace: Filter by namespace
        tags: Match memories with any of these tags
        has_all_tags: Match memories with ALL of these tags
        min_importance: Minimum importance (1-10)
        max_importance: Maximum importance (1-10)
        created_after: ISO datetime - only memories created after this
        created_before: ISO datetime - only memories created before this
        updated_after: ISO datetime - only memories updated after this
        min_access_count: Minimum times accessed
        never_accessed: Only memories never accessed
        order_by: Sort field
        order_desc: Sort descending
        limit: Maximum results
        offset: Skip first N results (pagination)
    """
    filters = QueryFilters(
        key_pattern=key_pattern,
        value_pattern=value_pattern,
        text_contains=text_contains,
        namespace=namespace,
        tags=tags,
        has_all_tags=has_all_tags,
        min_importance=min_importance,
        max_importance=max_importance,
        min_access_count=min_access_count,
        never_accessed=never_accessed,
        order_by=order_by,
        order_desc=order_desc,
        limit=limit,
        offset=offset,
    )

    # Parse datetime strings
    if created_after:
        filters.created_after = datetime.fromisoformat(created_after)
    if created_before:
        filters.created_before = datetime.fromisoformat(created_before)
    if updated_after:
        filters.updated_after = datetime.fromisoformat(updated_after)

    memories = storage.query(filters)
    return {
        "success": True,
        "count": len(memories),
        "offset": filters.offset,
        "limit": filters.limit,
        "memories": [
            {
                "key": m.key,
                "value": m.value[:200] + "..." if len(m.value) > 200 else m.value,
                "namespace": m.namespace,
                "tags": m.tags,
                "importance": m.importance,
                "created_at": m.created_at.isoformat(),
                "updated_at": m.updated_at.isoformat(),
                "access_count": m.access_count,
            }
            for m in memories
        ],
    }


@mcp.tool()
def memory_explore() -> dict:
    """Get statistics about the memory store: counts, namespaces, tags, importance distribution."""
    stats = storage.explore()
    return {
        "success": True,
        "total_count": stats.total_count,
        "namespaces": stats.namespaces,
        "top_tags": stats.tags,
        "importance_distribution": stats.importance_distribution,
        "date_range": {
            "oldest": stats.date_range[0].isoformat() if stats.date_range[0] else None,
            "newest": stats.date_range[1].isoformat() if stats.date_range[1] else None,
        },
        "avg_importance": stats.avg_importance,
        "total_access_count": stats.total_access_count,
        "semantic_available": stats.semantic_available,
    }


@mcp.tool()
def memory_search_weighted(
    query: str,
    namespace: str | None = None,
    tags: list[str] | None = None,
    limit: int = 10,
    recency_weight: float = 1.0,
    importance_weight: float = 1.0,
    relevance_weight: float = 1.0,
    recency_decay_days: float = 30.0,
) -> dict:
    """Search with combined recency x importance x relevance scoring.

    Args:
        query: Search query for relevance scoring
        namespace: Filter by namespace
        tags: Filter by tags
        limit: Maximum results
        recency_weight: Weight for recency component
        importance_weight: Weight for importance component
        relevance_weight: Weight for relevance component
        recency_decay_days: Days until recency score decays to ~37%
    """
    results = storage.search_weighted(
        query=query,
        namespace=namespace,
        tags=tags,
        limit=limit,
        recency_weight=recency_weight,
        importance_weight=importance_weight,
        relevance_weight=relevance_weight,
        recency_decay_days=recency_decay_days,
    )
    return {
        "success": True,
        "count": len(results),
        "memories": [
            {
                "key": sm.memory.key,
                "value": sm.memory.value[:200] + "..."
                if len(sm.memory.value) > 200
                else sm.memory.value,
                "namespace": sm.memory.namespace,
                "tags": sm.memory.tags,
                "importance": sm.memory.importance,
                "score": round(sm.score, 4),
                "recency_score": round(sm.recency_score, 4),
                "importance_score": round(sm.importance_score, 4),
                "relevance_score": round(sm.relevance_score, 4),
            }
            for sm in results
        ],
    }


@mcp.tool()
def memory_aggregate(
    group_by: Literal["namespace", "tag", "importance", "date"] = "namespace",
    namespace: str | None = None,
    min_importance: int | None = None,
) -> dict:
    """Aggregate memories by namespace, tag, importance, or date.

    Args:
        group_by: Dimension to group by ('namespace', 'tag', 'importance', 'date')
        namespace: Filter by namespace before aggregating
        min_importance: Filter by minimum importance before aggregating
    """
    filters = None
    if namespace or min_importance:
        filters = QueryFilters(
            namespace=namespace,
            min_importance=min_importance,
            limit=10000,
        )

    result = storage.aggregate(group_by=group_by, filters=filters)
    return {"success": True, **result}


def main() -> None:
    """Run the MCP server over stdio."""
    mcp.run()


if __name__ == "__main__":
    main()
