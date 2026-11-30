#!/usr/bin/env bash
# Run a command while other work keeps the machine's CPUs busy, as on a shared CI runner:
# to see a test fail as it does there, and to check that it no longer does.
#
#   scripts/with-load.sh <cpus> <command> [args…]
#   scripts/with-load.sh 2 docker compose run --rm -T tools scripts/acceptance.sh e2e/i3-draggable.spec.ts
#
# <cpus> busy processes run in a throwaway container, held to that many CPUs, at the same
# priority as everything else; the container goes when the command ends, however it ends.
# Half the machine's CPUs is a busy evening on the project's runner. Other services on the
# machine feel it too: keep the runs short.
set -euo pipefail

cpus=${1:?usage: with-load.sh <cpus> <command> [args...]}
shift
[[ $cpus =~ ^[1-9][0-9]*$ ]] || { echo "with-load.sh: <cpus> is a whole number" >&2; exit 2; }
(($# > 0)) || { echo "usage: with-load.sh <cpus> <command> [args...]" >&2; exit 2; }

name="floormesh-load-$$"
docker run -d --rm --name "$name" --cpus "$cpus" busybox:1.37 \
  sh -c "for i in \$(seq $cpus); do (while :; do :; done) & done; wait" >/dev/null
trap 'docker rm -f "$name" >/dev/null 2>&1 || true' EXIT INT TERM
echo "with-load.sh: $cpus busy CPU(s) in $name" >&2

"$@"
