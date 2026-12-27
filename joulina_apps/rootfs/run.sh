#!/usr/bin/with-contenv bashio
set -euo pipefail

TARGET="/config/custom_components/joulina_app_store"
mkdir -p "/config/custom_components"

changed=0
if [ ! -f "$TARGET/manifest.json" ] || ! cmp -s /bootstrap/joulina_app_store/manifest.json "$TARGET/manifest.json"; then
    changed=1
fi

rm -rf "$TARGET"
cp -a /bootstrap/joulina_app_store "$TARGET"

if [ "$changed" -eq 1 ]; then
    bashio::log.info "Joulina Apps component installed. Restarting Home Assistant once."
    bashio::core.restart
fi

bashio::log.info "Joulina Apps is ready. Open it from the Home Assistant Apps panel or sidebar."
while true; do
    bashio::log.info "Joulina Apps bootstrap is active; managed apps are handled by the Joulina panel."
    sleep 3600
done
