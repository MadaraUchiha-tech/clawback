# One image for the website, the API, the worker and the migrations. The command decides what it does.

FROM node:24-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web ./
RUN npx vite build

FROM python:3.13-slim AS api
COPY --from=ghcr.io/astral-sh/uv:0.14 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY api/pyproject.toml api/uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY api/src ./src
RUN uv sync --locked --no-dev --no-editable

FROM python:3.13-slim
RUN useradd --system --uid 10001 clawback
COPY --from=api /app/.venv /app/.venv
COPY --from=web /web/dist /app/website
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 WEBSITE=/app/website HOST=0.0.0.0 PORT=8000
USER clawback
EXPOSE 8000
CMD ["python", "-m", "clawback", "serve"]
