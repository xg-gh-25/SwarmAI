"""The knowledge standard: what is worth keeping, and how it is written, at every door
into the brain (SWARMAI.md, "What a DDD is for, and how it stays true": quality is made
when knowledge is extracted, checks stay light).

One copy, read by every extractor:

- CDF's session review puts it in its prompt (``core/ingestion/sources/s7_review``);
- every other extraction prompt carries it as ``block()`` (``core/ingestion/sources/
  extract_llm.build_prompt``: S3's person-written answers, S4 commits, S5 metrics, S6
  external content), and a pipeline run's report reads it from ``pipeline-v1 events``
  (``knowledge_standard``, the DELIVER card), so the units a Hive returns (S6) were made
  to it on the Hive;
- a new Brain's first-entry contract carries it (``core/brain_bootstrap/apply.entry_contract``),
  which is what the agent reads while it writes the entries.

Nothing checks an entry against it: it is what the extractor reads, not a gate.

- ``KEEP_ONLY_IF``, ``STANDS_ALONE``, ``ABSOLUTES``, ``NOT_KNOWLEDGE`` — the sentences,
  plain text (``ABSOLUTES``: what a claim without exceptions must rest on)
- ``WRITE_WHEN`` — when each destination is written; when its condition does not hold,
  nothing is written there (the fields it needs are required by the unit contract,
  ``contracts_v2``: applicability, a todo's next_step)
- ``sentences()`` — all of them, in order
- ``block()`` — all of them as one prompt section, the text extract_llm's prompt carries
- ``item(n, text)`` — one numbered prompt item, wrapped the way S7 lays its list out
"""
from __future__ import annotations

import textwrap

KEEP_ONLY_IF = ("Keep a unit only if all three hold: it is useful in another task; a capable "
                "person who was not here would go wrong or waste time without it; you can point "
                "to its evidence.")

STANDS_ALONE = ('Write each unit as situation (applicability: a recognisable trigger, not "when '
                'developing"), judgment (what; how for a process), reason (why; for a decision '
                "also rejected_alternatives) and evidence. It must stand on its own for a reader "
                'who was not here: no "above", "this" or "plan A".')

# A claim that holds without exception is the one a stale description breaks most often: a
# sample of a new Brain's entries checked against its repo found most errors in "only",
# "never" and "exactly one" taken from a design note or comment the code had moved past.
ABSOLUTES = ('A claim that something always, never or only happens, or that there is exactly '
             "one of something, rests on the thing that does it (the code, the configuration, "
             "a measured result) when there is one: a document, design note or comment that "
             "describes it can be out of date. When only a description says it, write it as "
             "what that description says.")

NOT_KNOWLEDGE = (
    "The state of the moment (not pushed, needs a build, not verified yet, a count that will "
    "change) is not knowledge and is not written into any unit.",
    "What one look at the code or the data answers (a signature, a schema, a constant's value, "
    "a file's layout) is no lesson.",
    "What is still open at the end of the work is one of three things, decided by the agent "
    "that extracts it: work it decided to leave for later is a todo (where its source may "
    "write one); a weak point that stays true until it is fixed, with the condition it goes "
    "wrong under and how to recognise it, is a pitfall; a state of the moment is written "
    "nowhere.",
    "Commit hashes, run ids, version numbers of a document and approval dates are evidence, "
    "not knowledge: they stay out of a unit's text.",
)

WRITE_WHEN = (
    "The general knowledge takes a unit only when its rule can be stated in one sentence that "
    "still holds with every project, document and incident taken out.",
    "A todo is exactly one piece of work of one project, with what is to be done, why it is "
    "not done yet and its first concrete step; a release step (push, build, restart, deploy) "
    "is never a todo, and a note on the progress of the work is not one.",
    "An event is a decision (and why), a milestone reached beyond the work itself (a release, a "
    "launch, first use by others, a sign-off) or an incident (and how it was resolved) "
    "that a session looking back a month later would still need; a step begun and finished "
    "within the same piece of work (a defect found and fixed while building it, a sync, a "
    "rebuild, a rollup of where things stand) is not one, nor is a feature or document that landed, a minor edit or "
    "an admin action, and a later step of work an event already records (designed, approved, "
    "landed, verified) adds to that event instead of being a new one.",
    "A project's knowledge takes one unit per durable lesson or decision that changes a future "
    "judgment in that project (a decision, a model, a pitfall with the sign that it is "
    "coming); the particulars of one incident, one module's wiring or a construction step are "
    "not a unit: what a piece of work did is in git and the run records, not in the project's "
    "knowledge.",
)

#: the width S7's numbered list is wrapped to
WIDTH = 89


def sentences() -> list[str]:
    """Every sentence of the standard, in order."""
    return [KEEP_ONLY_IF, STANDS_ALONE, ABSOLUTES, *NOT_KNOWLEDGE, *WRITE_WHEN]


def block() -> str:
    """Every sentence of the standard as one prompt section, one sentence per line: the
    text every ``extract_llm`` prompt carries (one rendering, so a test can find it)."""
    return ("The knowledge standard every door into the brain extracts to:\n"
            + "".join(f"- {sentence}\n" for sentence in sentences()))


def item(n: int, text: str) -> str:
    """``text`` as item *n* of a numbered prompt list (a hanging indent of three)."""
    return textwrap.fill(" ".join(text.split()), width=WIDTH, initial_indent=f"{n}. ",
                         subsequent_indent="   ", break_on_hyphens=False, break_long_words=False)
