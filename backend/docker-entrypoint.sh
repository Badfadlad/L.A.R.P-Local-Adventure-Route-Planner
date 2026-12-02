#!/bin/sh
# Docker-only SECRET_KEY bootstrap. If SECRET_KEY is not supplied, use a key
# generated on first start and persisted in the backend-secret volume.
# A supplied SECRET_KEY is used unchanged (the app still validates it).
set -eu

SECRET_DIR=/run/larp-secret
SECRET_FILE="$SECRET_DIR/secret_key"

fail() {
    echo "ERROR: Docker secret storage $SECRET_DIR is not usable by the backend user (uid $(id -u)): $1. Mount the backend-secret volume there, or set SECRET_KEY in .env." >&2
    exit 1
}

if [ -z "${SECRET_KEY:-}" ]; then
    if [ -e "$SECRET_FILE" ] && [ ! -r "$SECRET_FILE" ]; then
        fail "$SECRET_FILE exists but is not readable"
    fi
    if [ ! -s "$SECRET_FILE" ]; then
        umask 077
        if ! tmp="$(mktemp "$SECRET_DIR/.secret_key.XXXXXX" 2>/dev/null)"; then
            fail "cannot create a file in it"
        fi
        if ! python -c "import secrets; print(secrets.token_urlsafe(48))" > "$tmp" 2>/dev/null; then
            rm -f "$tmp"
            fail "cannot write to it"
        fi
        # mv -n: if another container won the race, keep its file.
        if ! mv -n "$tmp" "$SECRET_FILE" 2>/dev/null; then
            rm -f "$tmp"
            fail "cannot move the secret into place"
        fi
        rm -f "$tmp"
        note="generated now"
    else
        note="generated on first start"
    fi
    if ! SECRET_KEY="$(cat "$SECRET_FILE" 2>/dev/null)" || [ -z "$SECRET_KEY" ]; then
        fail "$SECRET_FILE cannot be read"
    fi
    export SECRET_KEY
    echo "SECRET_KEY not supplied; using persisted Docker secret ($note)"
fi

exec "$@"
