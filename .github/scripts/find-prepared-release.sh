#!/usr/bin/env bash
# When a release is published, and from which run's packages.
#
# Usage: find-prepared-release.sh ready          release.yml's last job: every other passed
#        find-prepared-release.sh tag <v tag>    release-publish.yml, on the tag
# In the checkout of the commit it is about.
#
# A release is public once two things happened, in either order: its packages passed
# (release.yml on that commit) and its tag v<VERSION> was pushed. Each looks for the other after
# it happened itself, so the later one always finds it:
# - `ready`: the commit has its tag -> start release-publish.yml on it. No tag -> nothing.
# - `tag`: a run on the commit passed -> run=<id> and version=<v> go to $GITHUB_OUTPUT, and it is
#   published. One is still going and its `ready` job has not started -> that job will find the
#   tag. It has started -> it may have looked before the tag was there: wait for the run's end
#   (seconds). No run at all -> start one on the tag. All failed -> say so: `ready` runs again
#   in a rerun that passes (release-rerun.yml reruns a run that only found no runner).
# Env: GH_TOKEN, GH_REPO; for `tag` GITHUB_OUTPUT; POLL_S (15).
set -euo pipefail

what="$1"
sha="$(git rev-parse HEAD)"      # GITHUB_SHA is the tag object for some events of an annotated tag
version="$(tr -d '[:space:]' < VERSION)"
tag="v$version"

# the commit the tag points at now: "<sha> refs/tags/v1.2.3", and "...^{}" with the commit of an
# annotated one after it; empty without the tag
tagged() {
  git ls-remote origin "refs/tags/$tag" "refs/tags/$tag^{}" | awk '{ sha = $1 } END { print sha }'
}

runs_of() {   # "<id> <status> <conclusion>", newest first
  gh api "repos/${GH_REPO}/actions/workflows/release.yml/runs?head_sha=${sha}&per_page=100" \
    --jq '.workflow_runs[] | select(.event == "push" or .event == "schedule" or .event == "workflow_dispatch")
          | "\(.id) \(.status) \(.conclusion)"'
}

start() {   # one lost answer must not leave a release waiting for a person
  for _ in 1 2 3; do
    gh workflow run "$@" && return 0
    sleep "${POLL_S:-15}"
  done
  return 1
}

case "$what" in
ready)
  if [ "$(tagged)" = "$sha" ]; then
    echo "$tag is on this commit: publishing it"
    start release-publish.yml --ref "$tag"
  else
    echo "$tag is not on this commit: its packages are ready, nothing is published"
  fi
  ;;
tag)
  if [ "$2" != "$tag" ]; then
    echo "::error::the tag is $2, but VERSION in its commit is $version"
    exit 1
  fi
  if [ "$(tagged)" != "$sha" ]; then
    echo "::error::$tag no longer points at $sha: the run on its new commit publishes it"
    exit 1
  fi
  # only "release not found" is no release; an answer that did not come is not
  if draft="$(gh release view "$tag" --json isDraft --jq .isDraft 2>&1)"; then
    if [ "$draft" != true ]; then
      echo "$tag is already public"
      exit 0
    fi
  elif ! grep -qi "release not found" <<< "$draft"; then
    echo "::error::cannot tell whether $tag is public: $draft"
    exit 1
  fi

  for look in $(seq 1 40); do
    runs="$(runs_of)"
    passed="$(awk '$3 == "success" && !id { id = $1 } END { print id }' <<< "$runs")"
    if [ -n "$passed" ]; then
      echo "run $passed prepared $tag"
      printf '%s\n' "run=$passed" "version=$version" >> "$GITHUB_OUTPUT"
      exit 0
    fi
    going="$(awk '$2 != "completed" { print $1 }' <<< "$runs" | sed '/^$/d')"
    if [ -z "$runs" ]; then
      # the push of the commit may have come seconds before the tag: look once more
      if [ "$look" -gt 1 ]; then
        echo "::notice::no packages were prepared for $tag: preparing them now, then it is published"
        start release.yml --ref "$tag"
        exit 0
      fi
    elif [ -z "$going" ]; then
      echo "::warning::the packages of $tag did not pass: it is published once a rerun of that run does"
      exit 0
    else
      ending=""
      for id in $going; do
        ending+="$(gh api "repos/${GH_REPO}/actions/runs/${id}/jobs?per_page=100" \
          --jq '.jobs[] | select(.name == "ready" and .conclusion != "skipped"
                            and (.status == "in_progress" or .status == "completed")) | .name')"
      done
      if [ -z "$ending" ]; then
        echo "::notice::the packages of $tag are still being prepared: it is published when they pass"
        exit 0
      fi
    fi
    sleep "${POLL_S:-15}"
  done
  echo "::error::the run preparing $tag did not end: start this workflow again on the tag once it has"
  exit 1
  ;;
*)
  echo "usage: find-prepared-release.sh ready | tag <v tag>" >&2
  exit 2
  ;;
esac
