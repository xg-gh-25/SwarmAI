"""Tests for runtime_hooks.py — file tracking, crash checkpoint, compaction note,
language reminder and the SubagentStop answer binding."""
import json
import pytest
import time
from pathlib import Path
from unittest.mock import MagicMock


@pytest.fixture
def session_context():
    """Minimal session_context dict."""
    return {"sdk_session_id": "test-session-123"}


class TestRegisterRuntimeHooks:

    def test_registers_the_runtime_hooks(self, session_context):
        """register_runtime_hooks wires its hooks into the registry."""
        from core.runtime_hooks import register_runtime_hooks
        from core.hook_builder import HookRegistry

        registry = HookRegistry()
        register_runtime_hooks(registry, session_context)

        sdk_hooks = registry.build_sdk_hooks()

        # PostToolUse: file_tracker + session_checkpoint + doc_rewrite_check
        assert "PostToolUse" in sdk_hooks
        # UserPromptSubmit: post_compact_injection + enforcement injector (chained)
        assert "UserPromptSubmit" in sdk_hooks
        # SubagentStop: the v1 answer binding
        assert "SubagentStop" in sdk_hooks
        names = {name for event in registry._hooks.values() for name, *_ in event}
        assert {"file_tracker", "agent_tool_audit", "post_compact_injection",
                "enforcement_injector"} <= names
        # their only output was state/corrections.jsonl, which nothing read
        assert not names & {"correction_capture", "subagent_capture"}


    @pytest.mark.asyncio
    @pytest.mark.parametrize("prompt", ["现在进度怎么样了，还剩什么", "ok",
                                        "[Swarm Out] A run you dispatched has ended."])
    async def test_every_turn_is_told_its_reply_is_read_alone(self, session_context, prompt):
        """What the CLI gets for a turn's prompt, a short one and SwarmAI's own included:
        the three reminders beside the language one, which they do not replace."""
        from core.hook_builder import HookRegistry
        from core.runtime_hooks import (
            _LANGUAGE_REMINDERS, CLAIM_REMINDER, FIX_REMINDER, REPLY_READER_REMINDER, register_runtime_hooks)

        registry = HookRegistry()
        register_runtime_hooks(registry, session_context)
        added = []
        for matcher in registry.build_sdk_hooks()["UserPromptSubmit"]:
            for hook in matcher.hooks:
                out = await hook({"hook_event_name": "UserPromptSubmit", "prompt": prompt}, None, None)
                added.append((out.get("hookSpecificOutput") or {}).get("additionalContext") or "")
        assert "\n".join(added).count(REPLY_READER_REMINDER) == 1
        assert "\n".join(added).count(CLAIM_REMINDER) == 1
        assert "\n".join(added).count(FIX_REMINDER) == 1
        if prompt.startswith("现在"):
            assert _LANGUAGE_REMINDERS["zh"] in "\n".join(added)


# ---------------------------------------------------------------------------
# HookRegistry chain: merge semantics
# ---------------------------------------------------------------------------

class TestCrashCheckpointRecovery:
    """At startup a crashed session's checkpoint JSON is removed; nothing is written
    to DailyActivity (the session's messages are summarized from the database)."""

    def test_recovery_removes_the_json_and_writes_no_daily_activity(self, tmp_path):
        from hooks.daily_activity_hook import recover_crash_checkpoint
        import unittest.mock as mock

        state_dir = tmp_path / "state"
        state_dir.mkdir(parents=True)
        checkpoint = state_dir / "session_checkpoint.json"
        checkpoint.write_text(json.dumps({
            "session_id": "crash-session-42", "ts": time.time() - 300,
            "tool_count": 15, "files_touched": ["/a.py", "/b.py"],
        }))
        ws = tmp_path / ".swarm-ai" / "SwarmWS"
        ws.mkdir(parents=True)
        with mock.patch("hooks.daily_activity_hook.STATE_DIR", state_dir):
            assert recover_crash_checkpoint() is True
        assert not checkpoint.exists()
        assert not (ws / "Knowledge" / "DailyActivity").exists()

    def test_no_checkpoint_returns_false(self, tmp_path):
        """No checkpoint file → returns False, no crash."""
        from hooks.daily_activity_hook import recover_crash_checkpoint
        import unittest.mock as mock
        state_dir = tmp_path / "state"
        state_dir.mkdir(parents=True)
        with mock.patch("hooks.daily_activity_hook.STATE_DIR", state_dir):
            assert recover_crash_checkpoint() is False

    def test_corrupt_checkpoint_deleted(self, tmp_path):
        from hooks.daily_activity_hook import recover_crash_checkpoint
        import unittest.mock as mock

        state_dir = tmp_path / "state"
        state_dir.mkdir(parents=True)
        checkpoint = state_dir / "session_checkpoint.json"
        checkpoint.write_text("not valid json at all")
        with mock.patch("hooks.daily_activity_hook.STATE_DIR", state_dir):
            recover_crash_checkpoint()
        assert not checkpoint.exists()


class TestMidSessionContentCheckpoint:

    @pytest.mark.asyncio
    async def test_checkpoint_writes_the_json_and_no_daily_activity(self, tmp_path, session_context):
        """The checkpoint is the JSON only; DailyActivity gets no mid-session block."""
        from core.runtime_hooks import create_session_checkpoint

        ws = tmp_path / "SwarmWS"
        checkpoint_path = str(tmp_path / "checkpoint.json")
        session_context["_files_touched"] = {"/src/foo.py", "/src/bar.py"}
        session_context["sdk_session_id"] = "content-test-1234"
        hook = create_session_checkpoint(
            session_context, checkpoint_path=checkpoint_path,
            interval=10,
        )
        for _ in range(10):
            await hook({}, None, MagicMock())
        assert json.loads(Path(checkpoint_path).read_text())["tool_count"] == 10
        assert not (ws / "Knowledge" / "DailyActivity").exists()

    @pytest.mark.asyncio
    async def test_checkpoint_json_has_no_git_commits(self, tmp_path, session_context):
        """No reader takes commits from the checkpoint, so it lists none."""
        from core.runtime_hooks import create_session_checkpoint

        checkpoint_path = str(tmp_path / "checkpoint.json")
        session_context["_files_touched"] = {"/x.py"}

        hook = create_session_checkpoint(
            session_context, checkpoint_path=checkpoint_path,
            interval=10,
        )

        for _ in range(10):
            await hook({}, None, MagicMock())

        data = json.loads(Path(checkpoint_path).read_text())
        assert "git_commits" not in data
        assert data["files_touched"] == ["/x.py"]

    @pytest.mark.asyncio
    async def test_no_write_when_no_new_content(self, tmp_path, session_context):
        """No DailyActivity write when nothing changed (no files, no commits)."""
        from core.runtime_hooks import create_session_checkpoint

        ws = tmp_path / "SwarmWS"
        checkpoint_path = str(tmp_path / "checkpoint.json")
        # Empty session — no files touched
        session_context["sdk_session_id"] = "empty-test-1234"

        hook = create_session_checkpoint(
            session_context, checkpoint_path=checkpoint_path,
            interval=10,
        )

        for _ in range(10):
            await hook({}, None, MagicMock())

        from datetime import datetime
        da_file = ws / "Knowledge" / "DailyActivity" / f"{datetime.now().strftime('%Y-%m-%d')}.md"
        # Should NOT exist — nothing to checkpoint
        assert not da_file.exists()


class TestHookRegistryChain:

    @pytest.mark.asyncio
    async def test_chain_merges_falsy_values(self):
        """Chained hooks should merge value=0 and value=False (not skip them)."""
        from core.hook_builder import HookRegistry

        registry = HookRegistry()

        async def hook_a(input_data, tool_use_id, context):
            return {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": "from_a"}}

        async def hook_b(input_data, tool_use_id, context):
            return {"reason": "extra_reason"}

        registry.register("TestEvent", hook_a, "hook_a")
        registry.register("TestEvent", hook_b, "hook_b")

        sdk_hooks = registry.build_sdk_hooks()
        # Get the chained function from the first HookMatcher
        chained_fn = sdk_hooks["TestEvent"][0].hooks[0]
        result = await chained_fn({}, None, None)

        # hookSpecificOutput from hook_a merged
        assert result["hookSpecificOutput"]["additionalContext"] == "from_a"
        # top-level reason from hook_b merged
        assert result["reason"] == "extra_reason"

    @pytest.mark.asyncio
    async def test_chain_skips_none_values(self):
        """Chained hooks should still skip None values."""
        from core.hook_builder import HookRegistry

        registry = HookRegistry()

        async def hook_a(input_data, tool_use_id, context):
            return {"reason": "keep_this", "systemMessage": None}

        registry.register("TestEvent", hook_a, "hook_a")
        # Need 2+ hooks to trigger chaining
        async def hook_b(input_data, tool_use_id, context):
            return {}
        registry.register("TestEvent", hook_b, "hook_b")

        sdk_hooks = registry.build_sdk_hooks()
        chained_fn = sdk_hooks["TestEvent"][0].hooks[0]
        result = await chained_fn({}, None, None)

        assert result.get("reason") == "keep_this"
        # None values are skipped — systemMessage should not be in result
        assert "systemMessage" not in result


# ---------------------------------------------------------------------------
# Phase 2: File tracker (PostToolUse)
# ---------------------------------------------------------------------------

class TestFileTracker:

    @pytest.mark.asyncio
    async def test_read_tool_tracked(self, session_context):
        """Read tool file_path is added to _files_touched."""
        from core.runtime_hooks import create_file_tracker

        hook = create_file_tracker(session_context)
        await hook(
            {"tool_name": "Read", "tool_input": {"file_path": "/foo/bar.py"}, "tool_response": "..."},
            "tu_1", MagicMock(),
        )
        assert "/foo/bar.py" in session_context["_files_touched"]

    @pytest.mark.asyncio
    async def test_edit_tool_tracked(self, session_context):
        """Edit tool file_path is tracked."""
        from core.runtime_hooks import create_file_tracker

        hook = create_file_tracker(session_context)
        await hook(
            {"tool_name": "Edit", "tool_input": {"file_path": "/src/main.py"}, "tool_response": "ok"},
            "tu_1", MagicMock(),
        )
        assert "/src/main.py" in session_context["_files_touched"]

    @pytest.mark.asyncio
    async def test_readonly_bash_not_tracked(self, session_context):
        """A read-only Bash command (no write target) does NOT populate _files_touched.

        (DoD2 tightened the old 'Bash never tracked' contract: Bash write
        targets ARE now tracked; a read-only command like `ls` still is not.)
        """
        from core.runtime_hooks import create_file_tracker

        hook = create_file_tracker(session_context)
        await hook(
            {"tool_name": "Bash", "tool_input": {"command": "ls"}, "tool_response": "..."},
            "tu_1", MagicMock(),
        )
        assert len(session_context.get("_files_touched", set())) == 0

    @pytest.mark.asyncio
    async def test_deduplication(self, session_context):
        """Same file read twice only appears once."""
        from core.runtime_hooks import create_file_tracker

        hook = create_file_tracker(session_context)
        for _ in range(3):
            await hook(
                {"tool_name": "Read", "tool_input": {"file_path": "/same.py"}, "tool_response": "..."},
                "tu_1", MagicMock(),
            )
        assert len(session_context["_files_touched"]) == 1

    # --- DoD2: complete the exclude signal (MultiEdit/NotebookEdit/Bash-write) ---

    @pytest.mark.asyncio
    async def test_multiedit_tracked(self, session_context):
        """DoD2: MultiEdit file_path is tracked (was invisible before)."""
        from core.runtime_hooks import create_file_tracker

        hook = create_file_tracker(session_context)
        await hook(
            {"tool_name": "MultiEdit", "tool_input": {"file_path": "/src/multi.py"}, "tool_response": "ok"},
            "tu_1", MagicMock(),
        )
        assert "/src/multi.py" in session_context["_files_touched"]

    @pytest.mark.asyncio
    async def test_notebookedit_tracked_via_notebook_path(self, session_context):
        """DoD2: NotebookEdit uses notebook_path (NOT file_path) — must still track."""
        from core.runtime_hooks import create_file_tracker

        hook = create_file_tracker(session_context)
        await hook(
            {"tool_name": "NotebookEdit", "tool_input": {"notebook_path": "/nb/analysis.ipynb"}, "tool_response": "ok"},
            "tu_1", MagicMock(),
        )
        assert "/nb/analysis.ipynb" in session_context["_files_touched"]

    @pytest.mark.asyncio
    async def test_bash_write_target_tracked(self, session_context):
        """DoD2: a Bash write target (`>`) lands in _files_touched (sibling-exclude)."""
        from core.runtime_hooks import create_file_tracker

        hook = create_file_tracker(session_context)
        await hook(
            {"tool_name": "Bash", "tool_input": {"command": "echo hi > /out/report.txt"}, "tool_response": ""},
            "tu_1", MagicMock(),
        )
        assert "/out/report.txt" in session_context["_files_touched"]

    @pytest.mark.asyncio
    async def test_bash_mv_dest_tracked(self, session_context):
        """DoD2: `mv src dest` records the DEST as touched."""
        from core.runtime_hooks import create_file_tracker

        hook = create_file_tracker(session_context)
        await hook(
            {"tool_name": "Bash", "tool_input": {"command": "mv /a/x.py /b/y.py"}, "tool_response": ""},
            "tu_1", MagicMock(),
        )
        assert "/b/y.py" in session_context["_files_touched"]


# ---------------------------------------------------------------------------
# Phase 2: Session checkpoint (PostToolUse)
# ---------------------------------------------------------------------------

class TestSessionCheckpoint:

    @pytest.mark.asyncio
    async def test_checkpoint_written_at_interval(self, tmp_path, session_context):
        """Checkpoint file written after N tool calls."""
        from core.runtime_hooks import create_session_checkpoint

        cp_path = str(tmp_path / "session_checkpoint.json")
        hook = create_session_checkpoint(session_context, checkpoint_path=cp_path, interval=5)

        for i in range(5):
            await hook(
                {"tool_name": "Bash", "tool_input": {}, "tool_response": "ok"},
                f"tu_{i}", MagicMock(),
            )

        assert Path(cp_path).exists()
        data = json.loads(Path(cp_path).read_text())
        assert data["session_id"] == "test-session-123"
        assert data["tool_count"] == 5

    @pytest.mark.asyncio
    async def test_no_checkpoint_before_interval(self, tmp_path, session_context):
        """No checkpoint written before reaching interval."""
        from core.runtime_hooks import create_session_checkpoint

        cp_path = str(tmp_path / "session_checkpoint.json")
        hook = create_session_checkpoint(session_context, checkpoint_path=cp_path, interval=10)

        for i in range(3):
            await hook(
                {"tool_name": "Bash", "tool_input": {}, "tool_response": "ok"},
                f"tu_{i}", MagicMock(),
            )

        assert not Path(cp_path).exists()

    @pytest.mark.asyncio
    async def test_checkpoint_includes_files_touched(self, tmp_path, session_context):
        """Checkpoint captures _files_touched from session_context."""
        from core.runtime_hooks import create_session_checkpoint

        session_context["_files_touched"] = {"/a.py", "/b.py"}
        cp_path = str(tmp_path / "session_checkpoint.json")
        hook = create_session_checkpoint(session_context, checkpoint_path=cp_path, interval=1)

        await hook({"tool_name": "Bash", "tool_input": {}, "tool_response": "ok"}, "tu_1", MagicMock())

        data = json.loads(Path(cp_path).read_text())
        assert set(data["files_touched"]) == {"/a.py", "/b.py"}

    @pytest.mark.asyncio
    async def test_checkpoint_overwrites_not_appends(self, tmp_path, session_context):
        """Checkpoint file is overwritten, not appended."""
        from core.runtime_hooks import create_session_checkpoint

        cp_path = str(tmp_path / "session_checkpoint.json")
        hook = create_session_checkpoint(session_context, checkpoint_path=cp_path, interval=1)

        await hook({"tool_name": "Bash", "tool_input": {}, "tool_response": "ok"}, "tu_1", MagicMock())
        await hook({"tool_name": "Bash", "tool_input": {}, "tool_response": "ok"}, "tu_2", MagicMock())

        # Should be 1 JSON object, not 2 lines
        content = Path(cp_path).read_text().strip()
        data = json.loads(content)  # would fail if multiple JSON objects
        assert data["tool_count"] == 2


# ---------------------------------------------------------------------------

class TestPostCompactInjection:

    @pytest.mark.asyncio
    async def test_injects_after_compaction(self, session_context):
        """After _compacted=True, next UserPromptSubmit injects additionalContext."""
        from core.runtime_hooks import create_post_compact_injection

        session_context["_compacted"] = True
        session_context["_files_touched"] = {"/a.py", "/b.py"}

        hook = create_post_compact_injection(session_context)
        result = await hook(
            {"prompt": "continue working"},
            None, MagicMock(),
        )

        hso = result.get("hookSpecificOutput", {})
        assert "additionalContext" in hso
        assert "/a.py" in hso["additionalContext"]
        assert "/b.py" in hso["additionalContext"]

    @pytest.mark.asyncio
    async def test_no_injection_without_compaction(self, session_context):
        """Without _compacted flag, no injection."""
        from core.runtime_hooks import create_post_compact_injection

        hook = create_post_compact_injection(session_context)
        result = await hook({"prompt": "hello"}, None, MagicMock())
        assert result == {}

    @pytest.mark.asyncio
    async def test_flag_cleared_after_injection(self, session_context):
        """_compacted flag is reset after injection — fire-once."""
        from core.runtime_hooks import create_post_compact_injection

        session_context["_compacted"] = True
        session_context["_files_touched"] = {"/a.py"}

        hook = create_post_compact_injection(session_context)
        await hook({"prompt": "first"}, None, MagicMock())

        # Second call — no injection
        result = await hook({"prompt": "second"}, None, MagicMock())
        assert result == {}

    @pytest.mark.asyncio
    async def test_empty_files_still_injects(self, session_context):
        """Even with no files touched, compaction injection fires with basic instructions."""
        from core.runtime_hooks import create_post_compact_injection

        session_context["_compacted"] = True

        hook = create_post_compact_injection(session_context)
        result = await hook({"prompt": "go"}, None, MagicMock())

        hso = result.get("hookSpecificOutput", {})
        assert "additionalContext" in hso


# ---------------------------------------------------------------------------
# UserPromptSubmit: per-turn enforcement injector (A: symmetric language,
# B: direct-mode adversarial reminder) — run_e57b7554
# ---------------------------------------------------------------------------

class TestEnforcementInjector:
    """create_enforcement_injector — a UserPromptSubmit hook that injects a
    per-turn additionalContext reminder. Signal A = input-derived language
    (Chinese/Japanese/Korean are named in that language; Latin-script text gets
    "reply in the same language as the user's message"). Observe-only.
    """

    def _hook(self, session_context):
        from core.runtime_hooks import create_enforcement_injector
        return create_enforcement_injector(session_context)

    @pytest.mark.asyncio
    async def test_A_cjk_message_injects_chinese_reminder(self, session_context):
        """A CJK-majority message → additionalContext tells me to respond in Chinese."""
        hook = self._hook(session_context)
        result = await hook({"prompt": "你能不能重新设计一下这个组件的布局"}, None, MagicMock())
        ac = result["hookSpecificOutput"]["additionalContext"]
        assert result["hookSpecificOutput"]["hookEventName"] == "UserPromptSubmit"
        assert "中文" in ac or "Chinese" in ac

    @pytest.mark.asyncio
    async def test_A_english_message_injects_same_language_reminder(self, session_context):
        """A Latin-script message → reply in the language of the user's message.
        It does not name English: Spanish or French text is Latin script too."""
        hook = self._hook(session_context)
        result = await hook({"prompt": "please redesign the layout of this component"}, None, MagicMock())
        ac = result["hookSpecificOutput"]["additionalContext"]
        assert "same language as the user's message" in ac
        assert "English" not in ac
        assert "Chinese" not in ac and "中文" not in ac

    @pytest.mark.asyncio
    async def test_A_symmetry_not_hardcoded_to_one_language(self, session_context):
        """The two directions must produce DIFFERENT reminders — proves A is
        input-derived, not a hardcoded single-language string."""
        hook = self._hook(session_context)
        zh = (await hook({"prompt": "帮我看看这个函数有没有问题"}, None, MagicMock()))["hookSpecificOutput"]["additionalContext"]
        en = (await hook({"prompt": "check this function for any problems please"}, None, MagicMock()))["hookSpecificOutput"]["additionalContext"]
        assert zh != en

    @pytest.mark.asyncio
    async def test_A_mostly_english_with_few_cjk_terms_stays_english(self, session_context):
        """Ratio-based, NOT any-CJK-present: an English sentence quoting a couple
        CJK product terms must NOT flip to Chinese."""
        hook = self._hook(session_context)
        result = await hook(
            {"prompt": "refactor the DddCard component and keep the 大脑 ontology bar intact for now"},
            None, MagicMock(),
        )
        ac = result.get("hookSpecificOutput", {}).get("additionalContext", "")
        # must not tell me to respond in Chinese on a mostly-English message
        assert "中文" not in ac
        assert "respond in Chinese" not in ac.lower()

    @pytest.mark.asyncio
    async def test_A_english_sentence_with_cjk_quote_stays_latin(self, session_context):
        """Gate-2 adversarial dead-zone: a clearly-English sentence quoting a couple
        CJK terms must classify as Latin (NOT silent, NOT Chinese). The char-ratio
        approach left this a 5-20% no-man's-land; weighing CJK-chars vs Latin-WORDS
        fixes it."""
        hook = self._hook(session_context)
        for msg in ("Quick reference for the 快速 lookup path please",
                    "fix the code here, there is a bug near 这里 in the parser"):
            ac = (await hook({"prompt": msg}, None, MagicMock()))["hookSpecificOutput"]["additionalContext"]
            assert "same language as the user's message" in ac
            assert "中文" not in ac

    @pytest.mark.asyncio
    async def test_A_chinese_with_english_tech_terms_stays_chinese(self, session_context):
        """The PROTECTED case (a common way to write): Chinese sentence structure with
        embedded English technical terms must stay Chinese — the exact R19 bug this
        hook exists to prevent. A char-ratio would mis-flip these to English."""
        hook = self._hook(session_context)
        for msg in ("帮我 review 一下这个 CI log 有没有问题",
                    "这个 pipeline 的 adversarial gate 为什么没触发 你 debug 一下"):
            ac = (await hook({"prompt": msg}, None, MagicMock()))["hookSpecificOutput"]["additionalContext"]
            assert ("中文" in ac or "Chinese" in ac)
            assert "English" not in ac

    # ── injected UI-state prefix must NOT pollute language classification ──
    _UI_BLOCK = (
        "## Current UI State\n"
        "This is what you are currently showing the user in the app "
        "(a request-time snapshot — it may change as they interact):\n"
        "- Canvas (output panel): closed, 1 output listed"
    )

    @pytest.mark.asyncio
    async def test_A_short_chinese_with_ui_prefix_stays_chinese(self, session_context):
        """THE live bug (2026-08-10): a short CJK message PREPENDED with the 30+
        English-word UI-state block was mis-flipped to English (weight 0.17 < 0.30).
        The block is system-injected proprioception, NOT the user's language — R19
        must classify only the user text. These exact messages misfired in prod."""
        hook = self._hook(session_context)
        for user in ("你给我说中文", "修语言 hook 的 bug", "你为什么又给我建新branch了", "commit 吗"):
            prompt = f"{self._UI_BLOCK}\n\n{user}"
            ac = (await hook({"prompt": prompt}, None, MagicMock()))["hookSpecificOutput"]["additionalContext"]
            assert "中文" in ac, f"expected Chinese reminder for {user!r}, got: {ac!r}"
            assert "respond in English" not in ac

    @pytest.mark.asyncio
    async def test_A_english_user_with_ui_prefix_stays_latin(self, session_context):
        """The mirror: a genuinely English user message under the UI block must still
        classify Latin (the strip must not over-correct toward Chinese)."""
        hook = self._hook(session_context)
        prompt = f"{self._UI_BLOCK}\n\nfix the language hook bug please"
        ac = (await hook({"prompt": prompt}, None, MagicMock()))["hookSpecificOutput"]["additionalContext"]
        assert "same language as the user's message" in ac
        assert "中文" not in ac


    @pytest.mark.asyncio
    async def test_A_ui_block_from_real_renderer_stays_chinese(self, session_context):
        """Build the UI block from the REAL renderer (not hand-written) so a future
        change to _render_ui_context_section that introduces a \\n\\n (which would
        break the seam) fails HERE instead of silently in prod."""
        from core.prompt_builder import _render_ui_context_section
        block = _render_ui_context_section(
            {"file_name": "EVOLUTION.md", "file_path": "/x/EVOLUTION.md",
             "canvas": {"open": False, "output_count": 1}}
        ).lstrip("\n")
        hook = self._hook(session_context)
        ac = (await hook({"prompt": f"{block}\n\n你给我说中文"}, None, MagicMock()))["hookSpecificOutput"]["additionalContext"]
        assert "中文" in ac
        assert "respond in English" not in ac

    @pytest.mark.asyncio
    async def test_A_legacy_open_file_header_stripped(self, session_context):
        """The OTHER leading header — '## Currently Open File' — must also be stripped
        (regression guard: it was untested, so dropping it from the tuple would slip)."""
        block = ("## Currently Open File\n"
                 "The user has `x.py` open in the editor (`/x.py`). "
                 "Consider this file as relevant context when responding.")
        hook = self._hook(session_context)
        ac = (await hook({"prompt": f"{block}\n\n改一下这个函数"}, None, MagicMock()))["hookSpecificOutput"]["additionalContext"]
        assert "中文" in ac
        assert "respond in English" not in ac

    @pytest.mark.asyncio
    async def test_A_heal_continuation_prepend_does_not_flip_chinese(self, session_context):
        """Finding #6b: heal-continuation is PREPENDED (`## Task Continuation …\\n\\n---\\n\\n{user}`),
        pushing the user text into a later segment. The system block must be dropped."""
        cont = ("## Task Continuation\n\nYou were working on a task and the system "
                "refreshed for health reasons. Continue seamlessly.\n\n"
                "**Original request:** fix the parser")
        hook = self._hook(session_context)
        prompt = f"{cont}\n\n---\n\n你继续修那个 parser 的问题"
        ac = (await hook({"prompt": prompt}, None, MagicMock()))["hookSpecificOutput"]["additionalContext"]
        assert "中文" in ac
        assert "respond in English" not in ac

    @pytest.mark.asyncio
    async def test_A_non_str_prompt_fail_safe(self, session_context):
        """Finding #4: a multimodal LIST prompt must not crash the classifier — the
        hook is fail-safe (returns {} on any error), never breaks the chain."""
        hook = self._hook(session_context)
        result = await hook({"prompt": [{"type": "text", "text": "hi"}]}, None, MagicMock())
        # A non-str prompt classifies to nothing → no reminder, and crucially NO crash
        # (the outer try/except would also catch, but _strip_injected_prefix's isinstance
        # guard means we return {} cleanly, not via the exception path).
        assert result == {}

    @pytest.mark.asyncio
    async def test_A_full_range_kana_and_hangul_are_non_english(self, session_context):
        """Kana and Hangul are their own languages: Japanese and Korean, never
        Chinese and never English."""
        hook = self._hook(session_context)
        for msg, name in (("こんにちは、これをレビューしてください", "日本語"), ("이것을 검토해 주세요 제발", "한국어")):
            ac = (await hook({"prompt": msg}, None, MagicMock())).get("hookSpecificOutput", {}).get("additionalContext", "")
            assert name in ac
            assert "English" not in ac and "中文" not in ac


    @pytest.mark.asyncio
    async def test_empty_prompt_returns_empty(self, session_context):
        """Empty prompt → {} (no injection)."""
        hook = self._hook(session_context)
        assert await hook({"prompt": ""}, None, MagicMock()) == {}

    # The CLI's own shape for a background-task notification: an English lead
    # paragraph, then the notification block. No user text anywhere in the turn.
    _NOTIFICATION_TURN = (
        "[SYSTEM NOTIFICATION - NOT USER INPUT]\n"
        "This is an automated background-task event, NOT a message from the user.\n"
        "Do NOT interpret this as user acknowledgement.\n\n"
        "<task-notification>\n<task-id>a1</task-id>\n<status>completed</status>\n"
        "<summary>Agent \"Run history purge facts\" finished</summary>\n"
        "<result>I traced every per-run store and every gate.</result>\n"
        "</task-notification>"
    )

    @pytest.mark.asyncio
    async def test_notification_turn_injects_no_language_line(self, session_context):
        """A background-task notification is not the user's message: no reminder at
        all. It used to say "respond in English" to a user who writes Chinese."""
        hook = self._hook(session_context)
        assert await hook({"prompt": self._NOTIFICATION_TURN}, None, MagicMock()) == {}

    @pytest.mark.asyncio
    async def test_all_system_turn_is_silent_not_read_as_english(self, session_context):
        """A turn that strips to nothing has no user language; the English system
        text is never classified in its place."""
        hook = self._hook(session_context)
        prompt = "## Current UI State\nCanvas: folded to the side rail, Artifacts tab"
        assert await hook({"prompt": prompt}, None, MagicMock()) == {}

    @pytest.mark.asyncio
    async def test_user_text_after_a_notification_still_sets_the_language(self, session_context):
        hook = self._hook(session_context)
        result = await hook({"prompt": self._NOTIFICATION_TURN + "\n帮我看看这个结果对不对"}, None, MagicMock())
        assert "中文" in result["hookSpecificOutput"]["additionalContext"]

    @pytest.mark.asyncio
    async def test_neutral_message_no_language_line(self, session_context):
        """A short ambiguous/symbol-only message → no Chinese flip (silent A is ok)."""
        hook = self._hook(session_context)
        ac = (await hook({"prompt": "ok"}, None, MagicMock())).get("hookSpecificOutput", {}).get("additionalContext", "")
        assert "中文" not in ac

    @pytest.mark.asyncio
    async def test_failsafe_never_raises(self, session_context, monkeypatch):
        """Observe-only + fail-safe: an internal error returns {} , never propagates."""
        import core.runtime_hooks as rh
        hook = self._hook(session_context)
        # force the language classifier to blow up
        monkeypatch.setattr(rh, "_classify_message_language", lambda p: (_ for _ in ()).throw(RuntimeError("boom")), raising=False)
        result = await hook({"prompt": "你好 just do it"}, None, MagicMock())
        assert result == {}

    @pytest.mark.asyncio
    async def test_same_turn_shape_matches_post_compact_precedent(self, session_context):
        """AC6: the injected shape matches what create_post_compact_injection returns
        (rides the same in-turn additionalContext merge path)."""
        from core.runtime_hooks import create_enforcement_injector, create_post_compact_injection
        enf = create_enforcement_injector(session_context)
        enf_out = await enf({"prompt": "你好帮我看看"}, None, MagicMock())
        # build the precedent's shape
        ctx = {"_compacted": True, "_files_touched": {"a.py"}}
        pc_out = await create_post_compact_injection(ctx)({"prompt": "x"}, None, MagicMock())
        assert set(enf_out.keys()) == set(pc_out.keys()) == {"hookSpecificOutput"}
        assert enf_out["hookSpecificOutput"]["hookEventName"] == pc_out["hookSpecificOutput"]["hookEventName"] == "UserPromptSubmit"
        assert isinstance(enf_out["hookSpecificOutput"]["additionalContext"], str)


class TestAgentToolAudit:
    """The SubagentStop hook hands the spawn prompt and the final answer to
    hook_bridge.on_subagent_stop, off the event loop; it writes no file of its own."""

    @pytest.mark.asyncio
    async def test_transcript_read_is_offloaded_not_on_event_loop(self, tmp_path, monkeypatch):
        """Gate-2 HIGH-A (RP53): the transcript read must run in a worker thread,
        not inline on the async event loop."""
        import threading
        import core.runtime_hooks as rh
        from core.run_protocol import hook_bridge
        loop_thread = threading.get_ident()
        seen = {}
        real = rh._read_subagent_prompt_head
        def _spy(path):
            seen["thread"] = threading.get_ident()
            return real(path)
        monkeypatch.setattr(rh, "_read_subagent_prompt_head", _spy)
        calls = []
        monkeypatch.setattr(hook_bridge, "on_subagent_stop",
                            lambda head, final, **kw: calls.append((head, final, kw)))
        transcript = tmp_path / "sub.jsonl"
        transcript.write_text(
            '{"isSidechain": true, "type": "user", "message": {"content": "Locate the file."}}\n'
        )
        hook = rh.create_agent_tool_audit_hook({"sdk_session_id": "sess-off"})
        await hook(
            {"agent_id": "a", "agent_transcript_path": str(transcript), "agent_type": "Explore",
             "last_assistant_message": "done"},
            None, MagicMock(),
        )
        assert "thread" in seen, "transcript read never happened"
        assert seen["thread"] != loop_thread, "transcript read ran ON the event loop (RP53)"
        assert len(calls) == 1
        head, final, kw = calls[0]
        assert "Locate the file." in head and final == "done"
        assert kw["transcript_path"] == str(transcript) and kw["completed_at"]


# ---------------------------------------------------------------------------
# run_1ec5ea9d: the checkpoint JSON lists no workspace commits
# ---------------------------------------------------------------------------

class TestCheckpointJson:

    @pytest.mark.asyncio
    async def test_workspace_commits_are_not_listed(self, tmp_path, session_context):
        import subprocess
        from core.runtime_hooks import create_session_checkpoint
        ws = tmp_path / "SwarmWS"
        ws.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=ws, check=True)
        (ws / "a.txt").write_text("x")
        subprocess.run(["git", "add", "."], cwd=ws, check=True)
        subprocess.run(["git", "-c", "user.email=a@b", "-c", "user.name=n", "commit", "-qm",
                        "chore: chore (3), framework (1)"], cwd=ws, check=True)
        session_context["_files_touched"] = {"/src/x.py"}
        hook = create_session_checkpoint(session_context, checkpoint_path=str(tmp_path / "c.json"),
                                         interval=1)
        await hook({}, None, MagicMock())
        data = json.loads((tmp_path / "c.json").read_text())
        assert "git_commits" not in data and "chore" not in json.dumps(data)


class TestV1StableCompletion:
    """The SwarmAI session's v1 hooks over hook_bridge (standalone T2): the run comes from
    the prompt's PIPELINE-HANDOUT line, never from session state."""

    @staticmethod
    def _store(tmp_path, run_id, nonce, monkeypatch, stores):
        from core.run_protocol import events as ev
        from core.run_protocol import hook_bridge as hb
        from core.run_protocol.store import AuditStore
        store = AuditStore(tmp_path / run_id, run_id, ev.EventAuthority())
        prompt = f"EXPERT-ID: correctness\n{hb.handout_line(run_id, nonce)}\nReview this diff"
        store.append_new(
            writer=store.authority.writer("cli"), kind="handout",
            at="2026-10-22T00:00:00+00:00", stage="review", round=1, attempt=1,
            payload={"expert_id": "correctness", "prompt_sha": hb.prompt_sha(prompt),
                     "nonce": nonce})
        stores[run_id] = store
        monkeypatch.setattr(hb, "store_for", lambda text: (
            stores[hb.parse_binding(text)[0]]
            if hb.parse_binding(text) and hb.parse_binding(text)[0] in stores else None))
        return store, prompt

    @pytest.mark.asyncio
    async def test_usage_failure_does_not_block_later_subagent_logic(self, tmp_path, monkeypatch):
        import core.runtime_hooks as hooks
        from core.run_protocol import hook_bridge as hb
        store, prompt = self._store(tmp_path, "run_one", "d" * 32, monkeypatch, {})
        context = {"sdk_session_id": "session_1"}
        await hooks.create_v1_review_handout_tracker(context)(
            {"tool_name": "Agent", "tool_input": {"prompt": prompt}}, "tool-1", None)
        transcript = tmp_path / "subagent.jsonl"
        transcript.write_text("\n".join([
            json.dumps({"type": "user", "message": {"content": prompt}}),
            json.dumps({"type": "assistant", "message": {"content": "NO FINDINGS"}}),
        ]) + "\n")
        monkeypatch.setattr("core.transcript_usage.usage_for_subagent",
                            lambda _path: {"input_tokens": 1, "output_tokens": 1,
                                           "cache_read_tokens": 0,
                                           "cache_creation_tokens": 0, "responses": 1})
        monkeypatch.setattr(hb, "record_usage",
                            lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("usage failed")))

        callback = hooks.create_agent_tool_audit_hook(context)
        await callback({"agent_transcript_path": str(transcript),
                        "agent_type": "adversarial-reviewer",
                        "last_assistant_message": "NO FINDINGS",
                        "cwd": str(tmp_path)}, None, None)

        assert any(row["kind"] == "answer" for row in store.read_events())

    @pytest.mark.asyncio
    async def test_tracker_binds_the_run_its_handout_line_names(self, tmp_path, monkeypatch):
        import core.runtime_hooks as hooks
        stores: dict = {}
        wrong, _ = self._store(tmp_path, "run_wrong", "e" * 32, monkeypatch, stores)
        right, prompt = self._store(tmp_path, "run_right", "f" * 32, monkeypatch, stores)
        context = {"sdk_session_id": "session_1"}
        result = await hooks.create_v1_review_handout_tracker(context)(
            {"tool_name": "Agent", "tool_input": {"prompt": prompt}}, "tool-right", None)
        assert result == {}
        assert [e["kind"] for e in right.read_events()] == ["handout", "spawn"]
        assert [e["kind"] for e in wrong.read_events()] == ["handout"]


@pytest.mark.asyncio
async def test_session_checkpoint_holds_only_what_its_reader_uses(tmp_path, session_context):
    """The crash-resume note (context_injector) reads tool_count and files_touched; the
    checkpoint carries nothing else."""
    from core.runtime_hooks import create_session_checkpoint
    from core.context_injector import _merge_crash_checkpoint

    session_context["_files_touched"] = {"a.py", "b.py"}
    cp_path = tmp_path / "cp.json"
    hook = create_session_checkpoint(session_context, checkpoint_path=str(cp_path), interval=1)
    await hook({"tool_name": "Bash", "tool_input": {}, "tool_response": "ok"}, "tu_x", MagicMock())
    data = json.loads(cp_path.read_text())
    assert set(data) == {"session_id", "ts", "tool_count", "files_touched"}
    assert data["files_touched"] == ["a.py", "b.py"]
    note = _merge_crash_checkpoint(cp_path)
    assert note and "1 tool calls" in note and "a.py" in note


# ---------------------------------------------------------------------------
# post-compact injection: the session's live runs come from the run log
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_pre_compact_reads_the_runs_the_session_owns(session_context, monkeypatch):
    """PreCompact records what pipeline_human.owned_runs reads for this session (the
    run's logged owner, projected into run.json); the post-compact note names those
    runs, never a stale session-context hint."""
    from core import hook_builder, pipeline_human
    from core.permission_manager import permission_manager
    from core.runtime_hooks import create_post_compact_injection
    asked = []
    monkeypatch.setattr(pipeline_human, "owned_runs",
                        lambda sid, status=None: asked.append(sid) or ["run_live1"])
    hooks, _, _ = await hook_builder.build_hooks(
        agent_config={"id": "default"}, enable_skills=False, resume_session_id=None, session_context=session_context,
        permission_manager=permission_manager)
    await hooks["PreCompact"][0].hooks[0]({"trigger": "auto"}, None, None)
    assert asked == ["test-session-123"]
    session_context["_active_pipeline_run_id"] = "run_stale"
    out = await create_post_compact_injection(session_context)({"prompt": "go"}, None, MagicMock())
    text = out["hookSpecificOutput"]["additionalContext"]
    assert "Active pipeline run: run_live1" in text and "run_stale" not in text


@pytest.mark.asyncio
async def test_pre_compact_still_flags_when_the_run_index_fails(session_context, monkeypatch):
    from core import hook_builder, pipeline_human
    from core.permission_manager import permission_manager

    def boom(*_a, **_k):
        raise OSError("unreadable")
    monkeypatch.setattr(pipeline_human, "owned_runs", boom)
    hooks, _, _ = await hook_builder.build_hooks(
        agent_config={"id": "default"}, enable_skills=False, resume_session_id=None, session_context=session_context,
        permission_manager=permission_manager)
    assert await hooks["PreCompact"][0].hooks[0]({"trigger": "manual"}, None, None) == {
        "decision": "approve"}
    assert session_context["_compacted"] is True and session_context["_compact_runs"] == []


def test_the_notes_ask_where_the_request_stands_and_what_exists_first():
    from core.runtime_hooks import CLAIM_REMINDER, FIX_REMINDER, REPLY_READER_REMINDER
    assert "what already works for them, what you do now and what is left" in REPLY_READER_REMINDER
    assert "Say what exists and how to reach it before you say what is missing" in CLAIM_REMINDER
    # a leftover that only moves a number is left; one that can lose something never is
    assert "take the next hundred cases like the last ones through your fix" in FIX_REMINDER
    assert "can lose work or data, let someone in, or leave something stuck" in FIX_REMINDER
    # nothing new without somebody who lacks it; no exception the person did not name
    assert "name who is stuck today without yours; when nobody is, leave it out" in FIX_REMINDER
    assert "is one question beside it, not a case in it" in FIX_REMINDER


def test_text_the_person_sends_holds_only_what_they_said_unless_they_asked_for_ideas():
    from core.runtime_hooks import REPLY_READER_REMINDER
    assert "holds only what they or the source said, unless they asked for your ideas" in REPLY_READER_REMINDER
    assert "name it beside the text in your reply, as theirs to add" in REPLY_READER_REMINDER
