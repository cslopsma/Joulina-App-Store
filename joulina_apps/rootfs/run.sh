#!/usr/bin/with-contenv bashio
set -euo pipefail

TARGET="/config/custom_components/joulina_app_store"
CONFIGURATION="/config/configuration.yaml"
mkdir -p "/config/custom_components"

changed=0
if [ ! -f "$TARGET/manifest.json" ] || ! cmp -s "/bootstrap/joulina_app_store/manifest.json" "$TARGET/manifest.json"; then
    changed=1
fi

rm -rf "$TARGET"
cp -a "/bootstrap/joulina_app_store" "$TARGET"

if [ -f "$CONFIGURATION" ] && ! grep -Eq '^[[:space:]]*joulina_app_store:[[:space:]]*($|#)' "$CONFIGURATION"; then
    printf '\n# Managed by the Joulina Apps add-on\njoulina_app_store:\n' >> "$CONFIGURATION"
    changed=1
elif [ ! -f "$CONFIGURATION" ]; then
    printf '# Managed by the Joulina Apps add-on\njoulina_app_store:\n' > "$CONFIGURATION"
    changed=1
fi

if [ "$changed" -eq 1 ]; then
    bashio::log.info "Joulina Apps Store installed from this add-on. Restarting Home Assistant after startup completes."
    (
        sleep 15
        bashio::core.restart || bashio::log.warning "Home Assistant restart must be completed manually"
    ) &
fi

bashio::log.info "Joulina Apps is ready. Store updates are delivered through Home Assistant Apps."
while true; do
    bashio::log.info "Joulina Apps bootstrap is active; managed apps update through the Joulina panel."
    sleep 3600
done
