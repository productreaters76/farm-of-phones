FROM python:3.12-slim

LABEL com.phonefarm.managed="true"
LABEL com.phonefarm.track="phone_free"

RUN apt-get update && apt-get install -y --no-install-recommends \
    adb \
    qemu-utils \
    iproute2 \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /opt/phonefarm-virtual
COPY runtimes/phone_free/entrypoint.sh /opt/phonefarm-virtual/entrypoint.sh
RUN chmod +x /opt/phonefarm-virtual/entrypoint.sh

EXPOSE 5555
ENTRYPOINT ["/opt/phonefarm-virtual/entrypoint.sh"]
