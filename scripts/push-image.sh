#!/usr/bin/env bash
# Push a release's image, as this machine's Docker holds it, to its registry as <version>
# and `latest`, a piece at a time.
#
#   REGISTRY_USER=… REGISTRY_TOKEN=… scripts/push-image.sh <image> <version>
#   scripts/push-image.sh registry.example.com/owner/floormesh 0.4.0
#
# The registry is behind a proxy that refuses requests of more than 100 MB, and `docker
# push` sends each layer in one: 0.4.0's Python packages are 109 MB. regctl, in a
# container, sends a layer of more than 25 MiB in pieces of that size. `docker save` hands
# it the layers as Docker built and compressed them (Docker's containerd image store), so
# the registry gets the image the release's SBOM describes, digests and all. It goes
# through a pipe, not a file: the project's runner is a container of its own, whose paths
# the Docker daemon does not see.
set -euo pipefail

image=${1:?usage: push-image.sh <image> <version>}
version=${2:?usage: push-image.sh <image> <version>}
if [[ -z ${REGISTRY_USER:-} || -z ${REGISTRY_TOKEN:-} ]]; then
  echo "push-image.sh: REGISTRY_USER and REGISTRY_TOKEN (a token with write:package) are not set" >&2
  exit 2
fi
registry=${image%%/*}
piece=$((25 * 1024 * 1024))

docker save "$image:$version" |
  docker run --rm -i -e REGISTRY_USER -e REGISTRY_TOKEN \
    --entrypoint sh ghcr.io/regclient/regctl:v0.8.3-alpine -euc '
      cat > /tmp/image.tar
      regctl registry set "$1" --skip-check --blob-max "$2" --blob-chunk "$2" # login checks
      printf %s "$REGISTRY_TOKEN" | regctl registry login "$1" -u "$REGISTRY_USER" --pass-stdin
      regctl image import "$3:$4" /tmp/image.tar
      regctl image copy "$3:$4" "$3:latest"
      regctl registry logout "$1"
    ' push-image.sh "$registry" "$piece" "$image" "$version"
echo "push-image.sh: $image:$version and $image:latest pushed"
