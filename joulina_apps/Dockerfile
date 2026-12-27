ARG BUILD_FROM=ghcr.io/home-assistant/amd64-base:3.21
FROM ${BUILD_FROM}

COPY rootfs/google_auth/app/requirements.txt /tmp/google-auth-requirements.txt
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
    xvfb \
    && pip3 install --break-system-packages -r /tmp/google-auth-requirements.txt

COPY rootfs/google_auth/app /app
COPY rootfs/google_auth/novnc/index.html /usr/share/novnc/index.html
COPY rootfs/bootstrap /bootstrap
COPY rootfs/module_supervisor.py /app/module_supervisor.py
COPY rootfs/google_auth_launcher.py /app/google_auth_launcher.py
COPY rootfs/run.sh /run.sh
RUN chmod a+x /run.sh

WORKDIR /app
CMD ["/run.sh"]
