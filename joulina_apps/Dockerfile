ARG BUILD_FROM=ghcr.io/home-assistant/amd64-base:3.21
FROM ${BUILD_FROM}

RUN apk add --no-cache \
    chromium \
    chromium-chromedriver \
    dbus \
    fluxbox \
    novnc \
    python3 \
    py3-aiohttp \
    py3-pip \
    websockify \
    x11vnc \
    xvfb

COPY rootfs/browser_novnc.html /usr/share/novnc/index.html
COPY rootfs/bootstrap /bootstrap
COPY rootfs/module_supervisor.py /app/module_supervisor.py
COPY rootfs/browser_launcher.py /app/browser_launcher.py
COPY rootfs/run.sh /run.sh
RUN chmod a+x /run.sh

WORKDIR /app
CMD ["/run.sh"]
