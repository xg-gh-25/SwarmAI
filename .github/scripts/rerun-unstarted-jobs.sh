#!/usr/bin/env bash
# Rerun a failed Release or CI run when its only failures are jobs no runner ever picked up.
#
# Usage: rerun-unstarted-jobs.sh <run id> [<attempt>]     (GH_REPO and GH_TOKEN set)
#
# GitHub sometimes finds no hosted runner for a job (macOS arm64 capacity, seen in three
# release runs): the job waits about 15 minutes and is cancelled with zero steps run, which
# fails the run and skips publish. The release run now publishes itself, so such a run would
# leave the release a draft until someone reran it. A job that ran a step and failed is a
# real result: then nothing is rerun and the run stays red for a person to read. CI's macOS
# job meets the same capacity gap, and a run of it cancelled that way would leave main red.
# A CI run that a newer one of the same branch and event has superseded is not rerun: CI cancels
# the in-progress runs of its concurrency group, so rerunning the old run would cancel the newer
# one, which tests a later commit anyway. A release run is always rerun: nothing cancels it, and
# its commit may be the one that is tagged.
#
# <attempt> is the attempt of the run that just failed. From the second one on, the rerun
# waits RERUN_WAIT_S seconds (default 300) before it checks and reruns: capacity that was
# missing for one 15-minute wait is often still missing right after it, and a rerun queued at
# once only spends the next attempt on the same gap. The check that the run is not superseded
# comes after the wait, so a commit pushed meanwhile still wins.
#
# SwarmAI's ship loop (backend/core/ship_ci.py, JOB_FAILED) tells such a job from a code red
# by this same rule, so it waits for a runner only on jobs this script would rerun: change both.
set -euo pipefail

run="$1"
attempt="${2:-1}"
if [ "$attempt" -ge 2 ]; then
  echo "attempt $attempt of run $run failed: waiting ${RERUN_WAIT_S:-300}s before rerunning"
  sleep "${RERUN_WAIT_S:-300}"
fi

# ':' is never in a git ref name, so it separates the fields even when the branch is empty
IFS=: read -r workflow branch event file <<< "$(gh api "repos/${GH_REPO}/actions/runs/${run}" \
  --jq '"\(.workflow_id):\(.head_branch // ""):\(.event):\(.path)"')"
if [ -n "$branch" ] && [[ "$file" == .github/workflows/ci.yml* ]]; then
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
