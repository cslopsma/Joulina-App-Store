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

export DISPLAY=:99
export XDG_RUNTIME_DIR=/tmp/runtime-root
mkdir -p "$XDG_RUNTIME_DIR" /data/chrome-profile
chmod 700 "$XDG_RUNTIME_DIR"

bashio::log.info "Joulina Apps Core is ready. Store modules and Google Auth runtime are active."
python3 /app/module_supervisor.py &
Xvfb :99 -screen 0 1440x900x24 -nolisten tcp &
fluxbox &
x11vnc -display :99 -forever -shared -rfbport 5900 -nopw -quiet &
websockify --web=/usr/share/novnc 8099 localhost:5900 &

while true; do
    if python3 /app/auth_bridge.py; then
        bashio::log.info "Google Auth browser completed normally"
    else
        bashio::log.warning "Google Auth browser stopped; Joulina Apps remains active. Check /tmp/joulina-chromedriver.log."
    fi
    sleep 10
done
