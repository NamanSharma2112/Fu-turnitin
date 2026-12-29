# One image for the web server, the background worker and the web pages.

FROM node:22-alpine AS pages
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM python:3.13-slim-bookworm AS packages
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/app
RUN pip install --no-cache-dir --root-user-action=ignore uv==0.11.32
WORKDIR /build
COPY pyproject.toml uv.lock ./
COPY engine/pyproject.toml engine/
COPY server/pyproject.toml server/
RUN uv sync --frozen --no-dev --all-packages --no-install-workspace
COPY engine/src engine/src
COPY server/src server/src
RUN uv sync --frozen --no-dev --all-packages --no-editable

FROM python:3.13-slim-bookworm
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin app && install -d -o app -g app -m 700 /data/files
COPY --from=packages /app /app
COPY --from=pages /web/dist /pages
ENV PATH=/app/bin:$PATH PYTHONUNBUFFERED=1 THESIS_FILES=/data/files THESIS_WEB=/pages
USER app
EXPOSE 8000
CMD ["thesis-server", "serve", "--host", "0.0.0.0"]
