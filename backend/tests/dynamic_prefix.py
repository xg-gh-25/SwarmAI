"""The per-turn prefix as ``session_router._compose_turn_prefix`` puts it on a query, from
the pieces it is made of: for tests of what a query carries."""
from types import SimpleNamespace

from core.session_router import (
    _build_dynamic_prefix_block, _decide_ui_block, _prepend_block_to_query,
)


def prefix_block(editor_context, recall_block=None, session_block=None):
    ui_block = _decide_ui_block(SimpleNamespace(), editor_context, first_query=True)
    return _build_dynamic_prefix_block(recall_block, ui_block, session_block=session_block)


def prefixed(query, editor_context, recall_block=None, session_block=None):
    return _prepend_block_to_query(query, prefix_block(editor_context, recall_block, session_block))
