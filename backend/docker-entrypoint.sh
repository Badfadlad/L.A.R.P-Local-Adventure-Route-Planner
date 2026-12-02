#!/bin/sh
# Docker-only SECRET_KEY bootstrap. If SECRET_KEY is not supplied, use a key
# generated on first start and persisted in the backend-secret volume.
# A supplied SECRET_KEY is used unchanged (the app still validates it).
set -eu

SECRET_DIR=/run/larp-secret
SECRET_FILE="$SECRET_DIR/secret_key"

if [ -z "${SECRET_KEY:-}" ]; then
    if [ ! -s "$SECRET_FILE" ]; then
        umask 077
        tmp="$(mktemp "$SECRET_DIR/.secret_key.XXXXXX")"
        python -c "import secrets; print(secrets.token_urlsafe(48))" > "$tmp"
        mv "$tmp" "$SECRET_FILE"
        echo "SECRET_KEY not supplied; using persisted Docker secret (generated now)"
    else
        echo "SECRET_KEY not supplied; using persisted Docker secret (generated on first start)"
    fi
    SECRET_KEY="$(cat "$SECRET_FILE")"
    export SECRET_KEY
fi

exec "$@"
