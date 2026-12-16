#!/usr/bin/env python3
"""Pollinate copy check: generic AI openers and unsupported claims in English text.

Warns on a generic opener in the first body line ("In today's rapidly evolving..."), an
unsupported superlative ("revolutionizing", "game-changing") and text that names nothing
(no named entities). The warnings inform a rewrite.

Usage:
    python geo_score.py /path/to/article.md --json
    python geo_score.py /path/to/article.md

Exit code 0 once the file was checked, 1 when it does not exist.
"""
import argparse
import json
import re
import sys
from pathlib import Path

# Anti-pattern openers that signal generic AI slop
GENERIC_OPENERS = [
    r"^In today's rapidly evolving",
    r"^In the ever-changing landscape",
    r"^As we navigate the",
    r"^In recent years,?\s",
    r"^The world of .* is changing",
    r"^It's no secret that",
    r"^There's no denying",
    r"^When it comes to",
    r"^In this article,? we",
]

# Unsupported superlatives (without evidence)
UNSUPPORTED_CLAIMS = [
    r"revolutioniz(?:ing|ed|es)",
    r"game.?chang(?:ing|er)",
    r"cutting.?edge",
    r"world.?class",
    r"best.?in.?class",
    r"industry.?leading",
    r"unprecedented",
]


def detect_anti_patterns(text: str) -> list[str]:
    """Detect anti-patterns that should trigger warnings."""
    warnings = []

    # Generic openers. Skip heading lines, check the first body line
    body_lines = [l for l in text.strip().split("\n") if l.strip() and not l.startswith("#")]
    first_body = body_lines[0] if body_lines else ""

    for pattern in GENERIC_OPENERS:
        if re.search(pattern, first_body, re.IGNORECASE):
            warnings.append(f"Anti-pattern: generic opener detected — '{first_body[:50]}...'")
            break

    # Unsupported superlatives
    for pattern in UNSUPPORTED_CLAIMS:
        matches = re.findall(pattern, text, re.IGNORECASE)
        if matches:
            warnings.append(f"Anti-pattern: unsupported superlative '{matches[0]}' — add evidence or remove")
            break

    # Zero named entities check
    named = re.findall(r'\b[A-Z][a-z]+(?:\s+[A-Z][a-z]+)+\b', text)
    if len(set(named)) == 0:
        warnings.append("Anti-pattern: zero named entities — generic content unlikely to be cited")

    return warnings


def check_content(file_path: Path) -> dict:
    """The warnings for a content file: {"warnings": [...]}."""
    return {"warnings": detect_anti_patterns(file_path.read_text(encoding="utf-8"))}


def main():
    parser = argparse.ArgumentParser(description="Pollinate copy check: generic openers and unsupported claims")
    parser.add_argument("file", type=Path, help="Path to article/narrative file")
    parser.add_argument("--json", action="store_true", help="Output JSON format")
    args = parser.parse_args()

    if not args.file.exists():
        result = {"error": f"File not found: {args.file}", "warnings": []}
        if args.json:
            print(json.dumps(result))
        else:
            print(f"ERROR: {args.file} not found")
        sys.exit(1)

    result = check_content(args.file)

    if args.json:
        print(json.dumps(result, indent=2))
    else:
        for w in result["warnings"]:
            print(f"  ⚠️  {w}")

    sys.exit(0)


if __name__ == "__main__":
    main()
