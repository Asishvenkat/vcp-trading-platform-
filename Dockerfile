FROM node:22-alpine AS client
COPY frontend/ /build/
RUN --mount=type=tmpfs,target=/build/node_modules \
    --mount=type=tmpfs,target=/root/.npm \
    cd /build && npm ci --no-audit --no-fund && npm run build

FROM python:3.12-slim-bookworm AS desk
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
ARG WITH_FYERS_SOCKET=false
COPY --chown=10001:10001 backend/ /app/backend/
COPY --from=client --chown=10001:10001 /build/dist/ /app/frontend/dist/
WORKDIR /app/backend
RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin pivot && \
    if [ "$WITH_FYERS_SOCKET" = true ]; then \
      python -m pip install --no-cache-dir -r requirements-fyers.txt; \
    else \
      python -m pip install --no-cache-dir -r requirements.txt; \
    fi
USER pivot
EXPOSE 3000
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 3000 --workers 1 --no-access-log"]
