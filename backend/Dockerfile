FROM python:3.12-slim

LABEL com.phonefarm.managed="true"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PHONEFARM_SCENARIOS_DIR=/app/scenarios \
    PHONEFARM_STATIC_DIR=/app/frontend/dist

WORKDIR /app

COPY backend/pyproject.toml /app/backend/pyproject.toml
COPY backend/src /app/backend/src

RUN pip install --no-cache-dir /app/backend

COPY scenarios /app/scenarios
COPY frontend/dist /app/frontend/dist

EXPOSE 8000

CMD ["uvicorn", "phonefarm.main:app", "--host", "0.0.0.0", "--port", "8000"]
