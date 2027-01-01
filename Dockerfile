# syntax=docker/dockerfile:1
# Imagem única (frappe + app rota + tela web do Emissor). Construída só no GitHub Actions.
ARG FRAPPE_BRANCH=version-16

FROM node:24-slim AS front
WORKDIR /front
COPY front/package.json front/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY front/ ./
RUN npx expo export --platform web --output-dir /emissor

FROM frappe/build:${FRAPPE_BRANCH} AS builder
ARG FRAPPE_BRANCH
USER frappe
RUN bench init --frappe-branch=${FRAPPE_BRANCH} --no-procfile --no-backups \
    --skip-redis-config-generation /home/frappe/frappe-bench
WORKDIR /home/frappe/frappe-bench
COPY --chown=frappe:frappe pyproject.toml apps/rota/pyproject.toml
COPY --chown=frappe:frappe rota apps/rota/rota
COPY --from=front --chown=frappe:frappe /emissor apps/rota/rota/public/emissor
RUN ./env/bin/python -m pip install --no-cache-dir -e apps/rota && \
    printf 'frappe\nrota\n' > sites/apps.txt && \
    bench build --app rota && \
    echo "{}" > sites/common_site_config.json && \
    find apps -mindepth 1 -path "*/.git" | xargs rm -fr
# Com os assets prontos, os node_modules do Frappe (vite, esbuild, vue; e os de flow, island-toolchain, studio e ui,
# que só constroem) só traziam alertas ao Trivy. Fica só o que o socketio.js usa, nas versões do package.json do
# Frappe; e o setuptools sai da 70.3 (CVE-2025-47273).
# O pyarrow sai da 25 (CVE-2026-111497, Brotli embutido): o Frappe v16 trava ~=25.0.0, mas só o DuckDB Sync, opcional, o usa.
RUN cd apps/frappe && \
    PACOTES=$(node -p 'const d=require("./package.json").dependencies; ["socket.io","@redis/client","cookie"].map(n=>n+"@"+d[n]).join(" ")') && \
    rm -rf node_modules && mkdir /tmp/realtime && cd /tmp/realtime && \
    npm install --no-audit --no-fund --omit=dev $PACOTES && \
    mv node_modules /home/frappe/frappe-bench/apps/frappe/node_modules && cd / && rm -rf /tmp/realtime && \
    find /home/frappe/frappe-bench/apps/frappe -mindepth 2 -type d -name node_modules -prune -exec rm -rf {} + && \
    /home/frappe/frappe-bench/env/bin/python -m pip install --no-cache-dir -U "setuptools>=78.1.1" "pyarrow>=26.0.1,<27" && \
    /home/frappe/frappe-bench/env/bin/python -m pip uninstall -y pip

FROM frappe/base:${FRAPPE_BRANCH}
# Nada instala pacote com a imagem no ar, e o pip embute o pkg_resources do setuptools 70.3 (CVE-2025-47273): sai o
# pip do sistema, a cópia do ensurepip e, no builder, o do env. Só "bench jupyter" e "bench get-app" precisariam dele.
# A fonte Liberation Sans tem as medidas da Arial, que a Nota Técnica 008 exige no DANFSe, de uma página só.
USER root
RUN apt-get update && apt-get install -y --no-install-recommends fonts-liberation && rm -rf /var/lib/apt/lists/*
RUN rm -rf "$(python3 -c 'import ensurepip; print(ensurepip.__path__[0])')" && \
    python3 -m pip uninstall -y --root-user-action=ignore pip
COPY deploy/nginx-acha-o-backend.sh /tmp/
RUN sh /tmp/nginx-acha-o-backend.sh && rm /tmp/nginx-acha-o-backend.sh
USER frappe
COPY --from=builder --chown=frappe:0 /home/frappe/frappe-bench /home/frappe/frappe-bench
WORKDIR /home/frappe/frappe-bench
# Os assets ficam na imagem, fora do volume de sites, para cada versão nova trazer os seus. O npm e o corepack do
# nvm (e os testes do nvm) não rodam em produção: só o node do socketio.js.
RUN mv sites/assets assets && \
    rm -rf /home/frappe/.nvm/test /home/frappe/.nvm/versions/node/*/lib/node_modules/npm \
      /home/frappe/.nvm/versions/node/*/lib/node_modules/corepack
COPY --chmod=755 deploy/entrypoint.sh /usr/local/bin/rota-entrypoint.sh
VOLUME ["/home/frappe/frappe-bench/sites", "/home/frappe/frappe-bench/logs"]
ENTRYPOINT ["/usr/local/bin/rota-entrypoint.sh"]
CMD ["/home/frappe/frappe-bench/env/bin/gunicorn", "--chdir=/home/frappe/frappe-bench/sites", \
     "--bind=0.0.0.0:8000", "--threads=4", "--workers=2", "--worker-class=gthread", \
     "--worker-tmp-dir=/dev/shm", "--timeout=120", "--preload", "frappe.app:application"]
