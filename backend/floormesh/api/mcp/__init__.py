"""The Model Context Protocol server: a site's maps for agents (ADR-0060).

`/mcp` speaks Streamable HTTP, without sessions, to agents holding an API token; its
tools go through the services the REST API uses, with the same permissions.
"""
