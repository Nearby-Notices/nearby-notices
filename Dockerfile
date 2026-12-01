# Nearby Notices: the website. Point NN_MODEL_API_BASE at any OpenAI-compatible endpoint (a local llama-server,
# Ollama, or a cloud provider through LiteLLM's naming). The SQLite cache lives in /data; mount a volume to keep it.
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

WORKDIR /app
# LITELLM_LOCAL_MODEL_COST_MAP: the model library reads its price list from the package, not from the internet at import.
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_NO_SYNC=1 NN_DB_PATH=/data/notices.sqlite \
    LITELLM_LOCAL_MODEL_COST_MAP=True PATH="/app/.venv/bin:$PATH"

COPY pyproject.toml uv.lock ./
COPY packages ./packages
RUN uv sync --frozen --no-dev --no-install-project

COPY nearby_notices ./nearby_notices
COPY templates ./templates
COPY static ./static
RUN uv sync --frozen --no-dev && mkdir -p /data

EXPOSE 8765
# The server starts straight from the built environment; `uv run` checked the project first on every start.
HEALTHCHECK --interval=30s --timeout=5s CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8765/health')"]
CMD ["uvicorn", "nearby_notices.app:app", "--host", "0.0.0.0", "--port", "8765"]
