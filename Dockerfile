# syntax=docker/dockerfile:1

FROM python:3.14-slim-trixie AS build
COPY --from=ghcr.io/astral-sh/uv:0.14 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
# The libraries first: they change less often than the code, so rebuilds are quick.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-dev --no-install-project
COPY src ./src
RUN uv sync --locked --no-dev --no-editable

FROM python:3.14-slim-trixie
RUN useradd --system --uid 10001 --no-create-home brainy
COPY --from=build /app/.venv /app/.venv
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 BRAINY_LISTEN_HOST=0.0.0.0
USER 10001
EXPOSE 8008
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --start-interval=1s \
    CMD ["python", "-c", "import urllib.request as r; r.urlopen('http://127.0.0.1:8008/readyz', timeout=4)"]
ENTRYPOINT ["brainy"]
CMD ["serve"]
