#!/usr/bin/env bash
# Rerun a failed Release or CI run when its only failures are jobs no runner ever picked up.
#
# Usage: rerun-unstarted-jobs.sh <run id>     (GH_REPO and GH_TOKEN set)
#
# GitHub sometimes finds no hosted runner for a job (macOS arm64 capacity, seen in three
# release runs): the job waits about 15 minutes and is cancelled with zero steps run, which
# fails the run and skips publish. The release run now publishes itself, so such a run would
# leave the release a draft until someone reran it. A job that ran a step and failed is a
# real result: then nothing is rerun and the run stays red for a person to read. CI's macOS
# job meets the same capacity gap, and a run of it cancelled that way would leave main red.
# A run that a newer run of the same workflow, branch and event has superseded is not rerun:
# CI cancels the in-progress runs of its concurrency group, so rerunning the old run would
# cancel the newer one, which tests a later commit anyway.
set -euo pipefail

run="$1"

# ':' is never in a git ref name, so it separates the fields even when the branch is empty
IFS=: read -r workflow branch event <<< "$(gh api "repos/${GH_REPO}/actions/runs/${run}" \
  --jq '"\(.workflow_id):\(.head_branch // ""):\(.event)"')"
if [ -n "$branch" ]; then
  newest="$(gh api -X GET "repos/${GH_REPO}/actions/workflows/${workflow}/runs" \
    -f branch="$branch" -f event="$event" -F per_page=1 --jq '.workflow_runs[0].id // empty')"
  if [ -n "$newest" ] && [ "$newest" != "$run" ]; then
    echo "run $run is superseded by run $newest on $branch: nothing to rerun"
    exit 0
  fi
fi
jobs="$(gh api "repos/${GH_REPO}/actions/runs/${run}/jobs?per_page=100" \
  --jq '.jobs[] | select(.conclusion == "failure" or .conclusion == "cancelled" or .conclusion == "timed_out") | "\(.conclusion)\t\(.steps | length)\t\(.name)"')"

if [ -z "$jobs" ]; then
  echo "run $run has no failed job: nothing to rerun"
  exit 0
fi
echo "$jobs"
if awk -F'\t' '$2 != 0 { found = 1 } END { exit !found }' <<< "$jobs"; then
  echo "run $run has a job that ran and failed: left for a person"
  exit 0
fi
echo "every failed job of run $run never started (no runner): rerunning them"
gh run rerun "$run" --failed
