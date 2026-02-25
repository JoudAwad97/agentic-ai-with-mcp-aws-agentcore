FROM ghcr.io/astral-sh/uv:python3.11-bookworm-slim
WORKDIR /app

ENV UV_SYSTEM_PYTHON=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_NO_PROGRESS=1 \
    PYTHONUNBUFFERED=1

COPY pyproject.toml pyproject.toml
RUN uv pip install -r pyproject.toml

RUN useradd -m -u 1000 apprunner && chown apprunner:apprunner /app

COPY --chown=apprunner:apprunner . .
RUN mkdir -p /app/.files

USER apprunner

EXPOSE 8000

CMD ["chainlit", "run", "app.py", "--host", "0.0.0.0", "--port", "8000"]
