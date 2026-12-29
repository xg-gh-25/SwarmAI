"""What a compiled JavaScript file's name may stand for in an import.

Used by the code graph (core/code_intel/graph_store) and by the Feature Map
(core/feature_map/files), which also runs in a replay's namespace, where only the few
modules of ``replay_ns.MODULES`` are: this one imports nothing, so it can be one of them.

- ``COMPILED_FROM`` — a compiled JavaScript extension → the source extensions it may name.
"""

#: an import may name a TypeScript source by what it compiles to (``./x.js`` for ``x.ts``):
#: the source extensions to look for when no file has the name itself
COMPILED_FROM = {".js": (".ts", ".tsx"), ".jsx": (".tsx",), ".mjs": (".mts",), ".cjs": (".cts",)}
