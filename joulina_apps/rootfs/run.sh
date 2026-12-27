#!/usr/bin/with-contenv bashio
set -euo pipefail

TARGET="/config/custom_components/joulina_app_store"
CONFIGURATION="/config/configuration.yaml"
REMOTE_REPOSITORY="cslopsma/Joulina-App-Store"
SOURCE_MARKER="$TARGET/.bootstrap_sha256"
mkdir -p "/config/custom_components"

activate_component() {
    local source_dir="$1"
    local source_hash="${2:-}"

    rm -rf "$TARGET"
    mkdir -p "$TARGET"
    cp -a "$source_dir/." "$TARGET/"
    if [ -n "$source_hash" ]; then
        printf '%s\n' "$source_hash" > "$SOURCE_MARKER"
    else
        rm -f "$SOURCE_MARKER"
    fi
}

install_remote_component() {
    local workdir archive checksum revision remote_base expected actual
    workdir="$(mktemp -d)"
    archive="$workdir/joulina-apps.zip"
    checksum="$workdir/SHA256SUMS"

    if ! curl --fail --silent --show-error --location --retry 2 \
        -H "Accept: application/vnd.github+json" \
        -H "X-GitHub-Api-Version: 2022-11-28" \
        "https://api.github.com/repos/$REMOTE_REPOSITORY/commits/main" \
        --output "$workdir/commit.json"; then
        bashio::log.warning "Joulina Apps update revision could not be resolved; using the installed component."
        rm -rf "$workdir"
        return 1
    fi
    revision="$(sed -n 's/^[[:space:]]*"sha":[[:space:]]*"\([0-9a-f]\{40\}\)".*/\1/p' "$workdir/commit.json" | head -n 1)"
    if [ -z "$revision" ]; then
        bashio::log.warning "Joulina Apps update revision response was invalid; using the installed component."
        rm -rf "$workdir"
        return 1
    fi
    remote_base="https://raw.githubusercontent.com/$REMOTE_REPOSITORY/$revision"

    if ! curl --fail --silent --show-error --location --retry 2 \
        "$remote_base/joulina-apps.zip" --output "$archive" \
        || ! curl --fail --silent --show-error --location --retry 2 \
        "$remote_base/SHA256SUMS" --output "$checksum"; then
        bashio::log.warning "Joulina Apps update could not be downloaded; using the installed component."
        rm -rf "$workdir"
        return 1
    fi

    expected="$(awk '$2 == "joulina-apps.zip" {print $1; exit}' "$checksum")"
    actual="$(sha256sum "$archive" | awk '{print $1}')"
    if [ -z "$expected" ] || [ "$actual" != "$expected" ]; then
        bashio::log.warning "Joulina Apps update checksum did not match; ignoring it."
        rm -rf "$workdir"
        return 1
    fi
    if [ -f "$SOURCE_MARKER" ] && [ "$(cat "$SOURCE_MARKER")" = "$actual" ]; then
        rm -rf "$workdir"
        return 1
    fi
    if ! unzip -q "$archive" -d "$workdir/extracted" \
        || [ ! -f "$workdir/extracted/joulina_app_store/manifest.json" ] \
        || ! grep -q '"domain"[[:space:]]*:[[:space:]]*"joulina_app_store"' \
            "$workdir/extracted/joulina_app_store/manifest.json"; then
        bashio::log.warning "Joulina Apps update archive is invalid; ignoring it."
        rm -rf "$workdir"
        return 1
    fi

    activate_component "$workdir/extracted/joulina_app_store" "$actual"
    rm -rf "$workdir"
    return 0
}

changed=0
if ! install_remote_component; then
    if [ ! -f "$TARGET/manifest.json" ]; then
        activate_component "/bootstrap/joulina_app_store"
        changed=1
    fi
else
    changed=1
fi

if [ -f "$CONFIGURATION" ] && ! grep -Eq '^[[:space:]]*joulina_app_store:[[:space:]]*($|#)' "$CONFIGURATION"; then
    printf '\n# Managed by the Joulina Apps add-on\njoulina_app_store:\n' >> "$CONFIGURATION"
    changed=1
elif [ ! -f "$CONFIGURATION" ]; then
    printf '# Managed by the Joulina Apps add-on\njoulina_app_store:\n' > "$CONFIGURATION"
    changed=1
fi

restart_if_changed() {
    if [ "$changed" -eq 1 ]; then
        bashio::log.info "Joulina Apps Store updated. Restarting Home Assistant once."
        bashio::core.restart
        changed=0
    fi
}

restart_if_changed
bashio::log.info "Joulina Apps is ready. The Store checks for safe public updates automatically."
while true; do
    sleep 21600
    if install_remote_component; then
        changed=1
        restart_if_changed
    fi
done
