FROM python:3.14-slim AS builder

COPY --from=ghcr.io/astral-sh/uv:0.11.7 /uv /uvx /bin/
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project

FROM python:3.14-slim

WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
COPY main.py tools.py ./

ENV PATH="/app/.venv/bin:$PATH" \
    MCP_HOST="0.0.0.0" \
    MCP_PORT="8787"

EXPOSE 8787
CMD ["python", "main.py"]
