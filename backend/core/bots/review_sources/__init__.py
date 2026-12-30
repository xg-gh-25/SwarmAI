"""Code-review sources of the ``code_review`` Bot input (docs/design/2026-12-08-bots-review.md
§4, §8). Each module here is one review system's adapter (``github``: through ``gh``; ``crux``: the internal code-review system, through an MCP server, ``builder-mcp`` by default) and
registers with ``bot_plugins.review.sources.register_review_source`` from its ``install()``."""
