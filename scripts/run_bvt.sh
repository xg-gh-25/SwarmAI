#!/usr/bin/env bash
# The backend Build-Verification-Test run: every file in backend/tests/bvt_manifest.txt
# (the CI pytest allowlist; why an allowlist: the manifest's own header). One command for
# CI (.github/workflows/ci.yml), validations.json and an agent's checks.
#   bash scripts/run_bvt.sh                    run them, but the `ci:` files (below)
#   bash scripts/run_bvt.sh --all              run every file: CI and a release
#   bash scripts/run_bvt.sh --serial           run them all in one process (-n 0)
#   bash scripts/run_bvt.sh --junit-dir <dir>  also write <dir>/bvt.xml (and
#                                              <dir>/serial.xml when the serial part runs)
#   bash scripts/run_bvt.sh --list             print the test paths only
# A listed file that does not exist fails the run before anything runs.
#
# Parallel when the machine affords it: the files run under xdist with `-n auto`, and
# backend/tests/conftest.py (pytest_configure, _compute_safe_worker_count) decides the real
# count from free memory and CPUs, down to serial when memory is short (a small CI runner
# then runs exactly as before). `--dist loadfile` keeps each file's tests in one worker, in
# their order. A manifest line `serial: <file>` names a file that does not give the same
# result in parallel (its comment says why): those run afterwards, in one process (a run
# that collects no test exits 5, so a serial file must hold one the -m filter keeps).
#
# A line `ci: <file>` names a slow file about one mechanism: whoever changes that mechanism
# runs it as the change's own test, and CI and a release (--all) run it on every push. A task's
# closing check runs once per task or more, so it leaves these out and says how many.
set -euo pipefail
mode=auto
all=0
junit_dir=""
while [ $# -gt 0 ]; do
  case "$1" in
    --list) mode=list; all=1 ;;
    --all) all=1 ;;
    --serial) mode=serial ;;
    --junit-dir) junit_dir="${2:?--junit-dir needs a directory}"; shift ;;
    *) echo "run_bvt.sh: unknown argument: $1" >&2; exit 2 ;;
  esac
  shift
done
# a relative --junit-dir is the caller's, not backend/'s
case "$junit_dir" in ""|/*) ;; *) junit_dir="$PWD/$junit_dir" ;; esac
cd "$(dirname "$0")/../backend"
parallel=()
serial=()
left=0
while IFS= read -r line || [ -n "$line" ]; do
  line="${line%%#*}"
  line="$(printf '%s' "$line" | tr -d '[:space:]')"
  [ -z "$line" ] && continue
  only_serial=0
  only_ci=0
  case "$line" in
    ci:*) only_ci=1; line="${line#ci:}" ;;
    serial:*) only_serial=1; line="${line#serial:}" ;;
  esac
  if [ ! -f "tests/$line" ]; then
    echo "bvt_manifest.txt lists a missing file: $line" >&2
    exit 1
  fi
  if [ "$only_ci" = 1 ] && [ "$all" = 0 ]; then left=$((left + 1)); continue; fi
  if [ "$only_serial" = 1 ]; then serial+=("tests/$line"); else parallel+=("tests/$line"); fi
done < tests/bvt_manifest.txt
if [ "$mode" = list ]; then
  printf '%s\n' ${parallel[@]+"${parallel[@]}"} ${serial[@]+"${serial[@]}"}
  exit 0
fi
if [ "$mode" = serial ]; then
  parallel+=(${serial[@]+"${serial[@]}"})
  serial=()
fi
echo "BVT: running $(( ${#parallel[@]} + ${#serial[@]} )) curated test files" \
  "(${#serial[@]} of them serially after the rest)"
if [ "$left" -gt 0 ]; then
  echo "BVT: $left slow files about one mechanism each are left to CI (--all runs them);" \
    "a change to that mechanism runs its file itself"
fi
# the checkout's own venv when it has one (backend/tests/conftest.py refuses any other
# python there; a worktree's .venv links the main checkout's), else the python on PATH (CI)
py=python
if [ -x .venv/bin/python ]; then py=.venv/bin/python; fi
if [ -n "$junit_dir" ]; then mkdir -p "$junit_dir"; fi
# one pytest run: $1 = the -n value, $2 = the junit file name, the rest = the test files.
# The code-intel grammars are put on disk by the test session itself, before any test runs
# (backend/tests/conftest.py pytest_sessionstart, tests/_grammar_setup.py).
run_part() {
  local workers="$1" junit="$2"
  shift 2
  local extra=()
  # a test that hits --timeout ends its worker (thread method: os._exit); xdist would start
  # another worker that runs the same file, that test included, up to 4 times per worker.
  # --max-worker-restart=0 ends the run at the first such end, as a serial run does.
  if [ "$workers" != 0 ]; then extra+=(--dist loadfile --max-worker-restart=0); fi
  if [ -n "$junit_dir" ]; then extra+=("--junitxml=$junit_dir/$junit"); fi
  "$py" -m pytest -n "$workers" ${extra[@]+"${extra[@]}"} --timeout=60 \
    --timeout-method=thread -q --tb=short -p no:cacheprovider -m "not slow and not pbt" "$@"
}
if [ "$mode" = serial ]; then first_workers=0; else first_workers=auto; fi
# both parts run, so one run shows every failure; the exit is the first part's failure
status=0
if [ ${#parallel[@]} -gt 0 ]; then
  run_part "$first_workers" bvt.xml "${parallel[@]}" || status=$?
fi
if [ ${#serial[@]} -gt 0 ]; then
  echo "BVT: the serial part, ${#serial[@]} files"
  rc=0
  run_part 0 serial.xml "${serial[@]}" || rc=$?
  if [ "$status" = 0 ]; then status=$rc; fi
fi
exit "$status"
