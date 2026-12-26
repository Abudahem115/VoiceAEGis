FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY pyproject.toml ./
COPY engine ./engine
COPY mock_mcp ./mock_mcp
COPY local_target ./local_target

RUN pip install --upgrade pip && pip install ".[local]"

EXPOSE 8080 8100
