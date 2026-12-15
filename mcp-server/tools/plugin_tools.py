"""
Plugin Tools

Tools for finding and listing Plugins (formerly CodeCollections).
All data is fetched from the Registry API.

Canonical MCP tool names are ``find_plugin`` and ``list_plugins``. The former
``find_codecollection`` / ``list_codecollections`` names are kept as
deprecated aliases (see the subclasses at the bottom of this module) because
external MCP clients still call them.
"""
import json
import logging
from typing import Dict, Any, List, Optional

from .base import BaseTool, ToolDefinition, ToolParameter

logger = logging.getLogger(__name__)


class FindPluginTool(BaseTool):
    """Search for plugins matching a query."""

    def __init__(self, registry_client):
        self._client = registry_client

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="find_plugin",
            description="Find the right plugin for your use case.",
            category="search",
            parameters=[
                ToolParameter(
                    name="query",
                    type="string",
                    description="Description of what you're looking for",
                    required=True
                ),
                ToolParameter(
                    name="max_results",
                    type="integer",
                    description="Maximum results",
                    required=False,
                    default=5
                )
            ]
        )

    async def execute(self, query: str, max_results: int = 5) -> str:
        """Find plugins via the Registry API."""
        try:
            plugins = await self._client.list_plugins()
        except Exception as e:
            logger.error(f"Registry API failed: {e}")
            return f"Search unavailable: {e}"

        # Client-side keyword matching until backend has semantic search
        query_lower = query.lower()
        query_words = set(query_lower.split())

        scored = []
        for plugin in plugins:
            score = 0
            name = (plugin.get('name') or '').lower()
            desc = (plugin.get('description') or '').lower()
            slug = (plugin.get('slug') or '').lower()
            text = f"{name} {desc} {slug}"

            if query_lower in name:
                score += 5
            if query_lower in desc:
                score += 3
            for word in query_words:
                if word in text:
                    score += 1

            if score > 0:
                scored.append((score, plugin))

        scored.sort(key=lambda x: x[0], reverse=True)
        results = [plugin for _, plugin in scored[:max_results]]

        if not results:
            return f"No plugins found matching: {query}"

        output = f"# Plugins for: {query}\n\n"
        output += f"Found {len(results)} result(s):\n\n"

        for i, plugin in enumerate(results, 1):
            output += f"## {i}. **{plugin.get('name')}**\n\n"
            output += f"**Slug:** {plugin.get('slug')}\n\n"
            if plugin.get('description'):
                output += f"**Description:** {plugin['description']}\n\n"
            if plugin.get('git_url'):
                output += f"**Repository:** [{plugin['git_url']}]({plugin['git_url']})\n\n"
            output += "---\n\n"

        return output


class ListPluginsTool(BaseTool):
    """List all available plugins."""

    def __init__(self, registry_client):
        self._client = registry_client

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="list_plugins",
            description="List all available plugins",
            category="info",
            parameters=[
                ToolParameter(
                    name="format",
                    type="string",
                    description="Output format",
                    required=False,
                    default="markdown",
                    enum=["markdown", "json", "summary"]
                )
            ]
        )

    async def execute(self, format: str = "markdown") -> str:
        """List all plugins from the Registry API."""
        try:
            plugins = await self._client.list_plugins()
        except Exception as e:
            logger.error(f"Registry API failed: {e}")
            return f"Failed to list plugins: {e}"

        if format == "json":
            return json.dumps({"plugins": plugins}, indent=2, default=str)

        output = f"# Plugins ({len(plugins)})\n\n"

        for plugin in plugins:
            slug = plugin.get('slug', '')
            cb_count = plugin.get('codebundle_count', 0)

            output += f"## **{plugin.get('name')}**\n\n"
            output += f"**Slug:** {slug}\n\n"
            output += f"**Skills:** {cb_count}\n\n"

            if plugin.get('description'):
                output += f"**Description:** {plugin['description']}\n\n"
            if plugin.get('git_url'):
                output += f"**Repository:** {plugin['git_url']}\n\n"
            output += "---\n\n"

        return output


# ---------------------------------------------------------------------------
# Deprecated MCP tool aliases. External MCP clients still call the old
# `find_codecollection` / `list_codecollections` names; these subclasses
# reuse the parent handlers and are removed in a later release.
# ---------------------------------------------------------------------------

class FindCodeCollectionTool(FindPluginTool):
    """Deprecated alias for `find_plugin`. Removed in a later release."""

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="find_codecollection",
            description=(
                "Deprecated alias for `find_plugin`. "
                "Removed in a later release."
            ),
            category="search",
            parameters=super().definition.parameters,
        )


class ListCodeCollectionsTool(ListPluginsTool):
    """Deprecated alias for `list_plugins`. Removed in a later release."""

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="list_codecollections",
            description=(
                "Deprecated alias for `list_plugins`. "
                "Removed in a later release."
            ),
            category="info",
            parameters=super().definition.parameters,
        )
