FROM node:22-alpine AS client
WORKDIR /build
COPY frontend/package*.json ./
RUN --mount=type=secret,id=build_ca \
    --mount=type=tmpfs,target=/root/.npm \
    if [ -f /run/secrets/build_ca ]; then export NODE_EXTRA_CA_CERTS=/run/secrets/build_ca; fi && \
    npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim-bookworm AS desk
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
ARG WITH_FYERS_SOCKET=false
WORKDIR /app/backend
COPY backend/requirements*.txt ./
RUN --mount=type=secret,id=build_ca \
    if [ -f /run/secrets/build_ca ]; then export PIP_CERT=/run/secrets/build_ca; fi && \
    useradd --uid 10001 --create-home --shell /usr/sbin/nologin pivot && \
    if [ "$WITH_FYERS_SOCKET" = true ]; then \
      python -m pip install --no-cache-dir -r requirements-fyers.txt; \
    else \
      python -m pip install --no-cache-dir -r requirements.txt; \
    fi
COPY --chown=10001:10001 backend/ /app/backend/
COPY --from=client /build/dist/ /app/frontend/dist/
RUN chown pivot:pivot /app/backend
USER pivot
EXPOSE 3000
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 3000 --workers 1 --no-access-log"]
