#!/bin/sh
# Make the random passwords and keys FloorMesh in production needs, in ./secrets, once.
# Existing ones are kept: run it again after an update, for the files a new version needs. The first administrator's password is printed: sign in with it,
# and change it (FloorMesh asks you to).
set -eu
cd "$(dirname "$0")"
umask 077
mkdir -p secrets
chmod 700 secrets

random() {
    # $1 characters from the kernel's random source, letters and digits only.
    LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom | head -c "$1"
}

secret() {
    if [ -s "secrets/$1" ]; then
        echo "secrets/$1: kept"
        return
    fi
    printf '%s' "$2" >"secrets/$1"
    # Readable by the containers' users (the directory itself is the host user's only).
    chmod 644 "secrets/$1"
    echo "secrets/$1: made"
}

secret postgres_password "$(random 32)"
secret s3_access_key "floormesh-$(random 8)"
secret s3_secret_key "$(random 40)"
secret secret_key "$(random 48)"
secret admin_password "$(random 20)"
secret metrics_token "$(random 40)" # Prometheus's, for /metrics (docs/operations.md)
# The identity providers people sign in with, client secrets included (docs/deploy.md):
# none until you write them in.
secret oidc_providers "[]"
echo "first administrator's password: $(cat secrets/admin_password)"
