#!/usr/bin/env bash
# Turn the draft release v<version> public, from the release run itself.
#
# Usage: publish-release.sh <version> <dir of this run's release files> <notes file>
#
# release.yml runs this as the publish job's last step, so it runs only once every target
# built and passed the clean-machine install, the Hive package passed its smoke test, CI
# passed on the tagged commit inside the same run, and the draft was created. A release
# used to go public only when an agent session flipped the draft about an hour after the
# tag; a session that ended first left it a draft for hours.
#
# - No notes file in the tagged commit (docs/releases/v<version>.md): the release stays a
#   draft, to be published by hand. The notes are written before the tag, so the tag means
#   "publish this".
# - Every file this run built must be on the draft with the same sha256 (the asset digest
#   GitHub records): a draft re-used after a re-tag can hold an earlier run's build, and a
#   missing or different file fails the step without publishing.
# - The notes' YAML frontmatter (docs/ files carry one) is dropped from the release body.
set -euo pipefail

version="$1"
files="$2"
notes="$3"
tag="v${version}"

if [ ! -f "$notes" ]; then
  echo "::notice::$notes is not in the tagged commit, so $tag stays a draft: publish it by hand"
  echo "$tag stays a draft (no release notes)"
  exit 0
fi

sha256() {
  if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1" | cut -d' ' -f1
  else shasum -a 256 "$1" | cut -d' ' -f1; fi
}

assets="$(gh release view "$tag" --json assets --jq '.assets[] | "\(.name) \(.digest)"')"
bad=0
for f in "$files"/*; do
  name="$(basename "$f")"
  want="$name sha256:$(sha256 "$f")"
  if ! grep -qxF "$want" <<< "$assets"; then
    echo "::error::$name on the draft $tag is missing or is not the file this run built"
    echo "not on the draft as built: $name"
    bad=1
  fi
done
[ "$bad" = 0 ] || exit 1

body="$(mktemp)"
awk 'NR == 1 && $0 == "---" { fm = 1; next }
     fm && $0 == "---"      { fm = 0; next }
     !fm' "$notes" > "$body"
gh release edit "$tag" --draft=false --latest --notes-file "$body"
echo "$tag is published"
