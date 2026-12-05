# syntax=docker/dockerfile:1.7
FROM vllm/vllm-openai:v0.34.0@sha256:20fdb089454afbb324efa4110a2c025ff7b27cc1a086e07aa580b18df8ad1ce1
LABEL org.opencontainers.image.source="https://github.com/acdevmedia/openwebui-base"
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]
ENV DEBIAN_FRONTEND=noninteractive OWUI_HOME=/opt/owui OWUI_ROOT=/workspace PYTHONUNBUFFERED=1 \
    VLLM_NO_USAGE_STATS=1 VLLM_DO_NOT_TRACK=1 HF_HUB_DISABLE_TELEMETRY=1 \
    S6_BEHAVIOUR_IF_STAGE2_FAILS=2 S6_CMD_WAIT_FOR_SERVICES_MAXTIME=0 S6_KILL_GRACETIME=30000 \
    S6_SERVICES_GRACETIME=60000 S6_VERBOSITY=1

RUN apt-get update && \
    apt-get install -y --no-install-recommends ca-certificates curl gnupg xz-utils openssl jq postgresql-common \
      openjdk-21-jre-headless tesseract-ocr tesseract-ocr-eng openssh-server util-linux procps iproute2 && \
    /usr/share/postgresql-common/pgdg/apt.postgresql.org.sh -y && \
    sed -i "s/^#\?create_main_cluster.*/create_main_cluster = false/" /etc/postgresql-common/createcluster.conf && \
    apt-get update && \
    apt-get install -y --no-install-recommends postgresql-18=18.7-1.pgdg24.04+5 postgresql-client-18 \
      postgresql-18-pgvector=0.8.7-2.pgdg24.04+1 && \
    rm -rf /var/lib/apt/lists/* /etc/ssh/ssh_host_*

ARG S6_VERSION=v3.2.3.2
RUN cd /tmp && \
    for arch in noarch x86_64; do curl -fsSLO "https://github.com/just-containers/s6-overlay/releases/download/${S6_VERSION}/s6-overlay-${arch}.tar.xz"; done && \
    printf '%s\n' \
      "5379750ed30a84bbd2e2dd74847ba6b5bd29cd0b2e3ea2ec58049b57eb2eda12  s6-overlay-noarch.tar.xz" \
      "e6befcc96a437a3831386ecfc51808c5d3e939dc5fe3c02ae9284599e8aa2408  s6-overlay-x86_64.tar.xz" | sha256sum -c - && \
    for arch in noarch x86_64; do tar -C / -Jxpf "s6-overlay-${arch}.tar.xz"; done && rm -f s6-overlay-*

RUN mkdir -p /opt/tika && \
    curl -fsSL -o /opt/tika/tika-server.jar https://archive.apache.org/dist/tika/3.4.0/tika-server-standard-3.4.0.jar && \
    echo "1ec5ae58fcd3116e6955c8c9dad992e137c686e5deade4e63bd52e04b8fc660e037dcc9915b028e17079029881852d07427aae983697abb47d310a29158d6638  /opt/tika/tika-server.jar" | sha512sum -c - && \
    help=$(java -jar /opt/tika/tika-server.jar --help 2>&1 || true); grep -q -- --host <<< "$help" && grep -q -- --port <<< "$help"

RUN useradd --system --uid 1001 --user-group --no-create-home --shell /usr/sbin/nologin owui && \
    useradd --system --uid 1002 --user-group --no-create-home --shell /usr/sbin/nologin searxng && \
    useradd --system --uid 1003 --user-group --no-create-home --shell /usr/sbin/nologin tika

# Open WebUI in its own CPU-only virtualenv: its transformers pin conflicts with vLLM's.
RUN unset UV_OVERRIDE UV_CONSTRAINT UV_INDEX_URL UV_EXTRA_INDEX_URL; \
    echo "torch==2.15.0+cpu" > /tmp/constraints.txt && \
    uv venv --python /usr/bin/python3.12 /opt/venvs/openwebui && \
    uv pip install --python /opt/venvs/openwebui/bin/python --index-url https://download.pytorch.org/whl/cpu torch==2.15.0+cpu && \
    uv pip install --python /opt/venvs/openwebui/bin/python --constraints /tmp/constraints.txt \
      --extra-index-url https://download.pytorch.org/whl/cpu --index-strategy unsafe-best-match \
      "open-webui[postgres]==0.13.5" && \
    uv pip check --python /opt/venvs/openwebui/bin/python && \
    /opt/venvs/openwebui/bin/python -c 'import torch, psycopg, pgvector; assert "+cpu" in torch.__version__' && \
    test -x /opt/venvs/openwebui/bin/open-webui && rm /tmp/constraints.txt

# Open WebUI refreshes its static assets at every start.
RUN chown -R owui:owui /opt/venvs/openwebui/lib/python3.12/site-packages/open_webui/static

ARG SEARXNG_COMMIT=e734a72f5e87de5ab424006fb40b745c93dc9bbe
RUN unset UV_OVERRIDE UV_CONSTRAINT UV_INDEX_URL UV_EXTRA_INDEX_URL; \
    mkdir -p /opt/searxng && \
    curl -fsSL "https://github.com/searxng/searxng/archive/${SEARXNG_COMMIT}.tar.gz" | tar xz --strip-components=1 -C /opt/searxng && \
    uv venv --python /usr/bin/python3.12 /opt/venvs/searxng && \
    uv pip install --python /opt/venvs/searxng/bin/python -r /opt/searxng/requirements.txt -r /opt/searxng/requirements-server.txt && \
    printf 'VERSION_STRING = "%s"\nVERSION_TAG = "%s"\nDOCKER_TAG = "%s"\nGIT_URL = "https://github.com/searxng/searxng"\nGIT_BRANCH = "master"\n' \
      "${SEARXNG_COMMIT:0:9}" "${SEARXNG_COMMIT:0:9}" "${SEARXNG_COMMIT:0:9}" > /opt/searxng/searx/version_frozen.py && \
    cd /opt/searxng && PYTHONPATH=/opt/searxng /opt/venvs/searxng/bin/python -c 'import searx.version'

COPY scripts /opt/owui/scripts
COPY schemas /opt/owui/schemas
COPY config /opt/owui/config
COPY examples /opt/owui/examples
COPY rootfs/ /
RUN mkdir -p /opt/owui/bin /opt/owui/lock && \
    chmod 755 /opt/owui/scripts/*.sh /opt/owui/scripts/*.py /opt/owui/scripts/owui-manifest && \
    for f in /etc/s6-overlay/s6-rc.d/*/run /etc/s6-overlay/s6-rc.d/*/finish; do [[ -e "$f" ]] && chmod 755 "$f"; done && \
    ln -s ../scripts/owui-manifest /opt/owui/bin/owui-manifest && \
    ln -s ../scripts/healthcheck.sh /opt/owui/bin/healthcheck.sh && \
    ln -s ../scripts/backup.sh /opt/owui/bin/backup.sh && \
    ln -s ../scripts/restore.sh /opt/owui/bin/restore.sh && \
    ln -s ../scripts/connection-info.sh /opt/owui/bin/connection-info.sh

# Prove the argument renderer against the flags this vLLM really has.
RUN /usr/bin/python3 -c 'import yaml, jsonschema, huggingface_hub, aiohttp' && \
    /usr/bin/python3 /opt/owui/scripts/introspect-vllm.py /opt/owui && \
    /opt/owui/bin/owui-manifest validate /opt/owui/examples/granite.model.yaml && \
    /opt/owui/bin/owui-manifest vllm-args --check /opt/owui/examples/granite.model.yaml && \
    cp /opt/owui/examples/granite.model.yaml /opt/owui/model.yaml && \
    uv pip freeze --python /usr/bin/python3 > /opt/owui/lock/vllm.txt && \
    uv pip freeze --python /opt/venvs/openwebui/bin/python > /opt/owui/lock/openwebui.txt && \
    uv pip freeze --python /opt/venvs/searxng/bin/python > /opt/owui/lock/searxng.txt

EXPOSE 8080 5432 22
HEALTHCHECK --interval=30s --timeout=10s --start-period=60m CMD /opt/owui/bin/healthcheck.sh live
ENTRYPOINT ["/init"]
CMD []
