# syntax=docker/dockerfile:1.7

FROM node:22-alpine AS frontend-build

WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build


FROM python:3.11-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    WEB_PORT=8787

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN python -m pip install --no-cache-dir --upgrade pip \
    && python -m pip install --no-cache-dir -r requirements.txt

COPY backend ./backend
COPY system_prompt.txt ./
COPY .env.example ./
COPY --from=frontend-build /app/frontend/dist ./frontend/dist

RUN mkdir -p data logs

EXPOSE 8787

CMD ["python", "-m", "backend.app.main", "--host", "0.0.0.0", "--port", "8787"]
