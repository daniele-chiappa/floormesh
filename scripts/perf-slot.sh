#!/usr/bin/env bash
# A test that times code, run through the machine's queue of performance tests when it
# has one: one such test at a time, so that two do not slow each other down, nor a test
# run meanwhile slow this one. PERF_SLOT_URL is the queue's server, PERF_SLOT_TOKEN the
# project's token there (CI: the repository's variable and secret of these names).
# Without them, or with the server out of reach, the test runs as it is.
#
#   scripts/perf-slot.sh LABEL COMMAND [ARGS...]
#
# LABEL names the test, always the same for the same test: the queue estimates a test's
# time from its last runs. A test that waited longer than PERF_SLOT_MAX_WAIT (20m by
# default), or found the queue full, is told as not measured, not as failed.
set -uo pipefail

label=$1
shift
if [[ -z ${PERF_SLOT_URL:-} || -z ${PERF_SLOT_TOKEN:-} ]]; then
  exec "$@"
fi

client=$(mktemp)
trap 'rm -f "$client"' EXIT
if ! curl -fsS -m 10 "$PERF_SLOT_URL/client" -o "$client"; then
  echo "perf-slot: the queue's server is out of reach: $label runs without it" >&2
  "$@"
  exit
fi
sh "$client" run --label "$label" --max-wait "${PERF_SLOT_MAX_WAIT:-20m}" -- "$@"
code=$?
if ((code == 75)); then
  # CI shows it as a warning on the run's page.
  echo "::warning::$label not measured: the queue of performance tests was full, or the wait too long"
  exit 0
fi
exit "$code"
