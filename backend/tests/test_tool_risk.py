"""core/tool_risk: the class of a tool call, from declarations only.

What is tested here: the built-in tools' fixed classes and the one-direction rule
(tool_risk names a class, gates decide; it imports no gate). The MCP order (override >
declaration table > MCP annotations > nothing declared) and the gate that uses it are
tested in test_mcp_approval_by_declaration.py.
"""

from __future__ import annotations

from core.tool_risk import RiskClass, decide


class TestClassifyBuiltins:
    def test_read_tools(self):
        assert decide("Read").risk is RiskClass.READ
        assert decide("Glob").risk is RiskClass.READ
        assert decide("Grep").risk is RiskClass.READ

    def test_web_read_tools_are_read(self):
        # WebFetch/WebSearch retrieve, they do not change off-machine state.
        assert decide("WebFetch").risk is RiskClass.READ
        assert decide("WebSearch").risk is RiskClass.READ

    def test_write_local(self):
        assert decide("Write").risk is RiskClass.WRITE_LOCAL
        assert decide("Edit").risk is RiskClass.WRITE_LOCAL

    def test_exec(self):
        assert decide("Bash").risk is RiskClass.EXEC

    def test_agent_and_skill_are_not_external(self):
        # Spawning a sub-agent / invoking a skill is in-process orchestration.
        assert decide("Task").risk is RiskClass.READ
        assert decide("Skill").risk is RiskClass.READ
        assert decide("TodoWrite").risk is RiskClass.READ

    def test_an_mcp_tool_with_no_source_is_undeclared(self):
        assert decide("mcp__slack-mcp__post_message").risk is RiskClass.UNDECLARED
        assert decide("mcp__crm__get_record").risk is RiskClass.UNDECLARED


class TestOneDirectionInvariant:
    """tool_risk must not import security_hooks (one-direction: CLASS not ACTION)."""

    def test_tool_risk_does_not_import_security_hooks(self):
        import core.tool_risk as tr
        import core.mcp_declarations as md
        import inspect

        for mod in (tr, md):
            src = inspect.getsource(mod)
            # Check actual IMPORT statements, not prose mentions in docstrings/comments.
            import_lines = [
                ln for ln in src.splitlines()
                if ln.strip().startswith(("import ", "from "))
            ]
            joined_imports = "\n".join(import_lines)
            assert "security_hooks" not in joined_imports, mod.__name__
            assert "fnmatch" not in joined_imports
            assert 'rm -rf /' not in src
