ARG BUILD_FROM=ghcr.io/home-assistant/amd64-base:3.21
FROM ${BUILD_FROM}

RUN apk add --no-cache \
    python3 \
    py3-pip

COPY rootfs/bootstrap /bootstrap
COPY rootfs/module_supervisor.py /app/module_supervisor.py
COPY rootfs/run.sh /run.sh
RUN chmod a+x /run.sh

WORKDIR /app
CMD ["/run.sh"]
