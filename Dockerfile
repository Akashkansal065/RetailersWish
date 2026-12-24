# One image: the web server, the built screens, and the backup job.
FROM node:22-slim AS screens
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend ./
RUN npm run build

FROM python:3.13-slim-trixie
# pg_dump must be at least as new as the database server, which is version 17.
RUN apt-get update && apt-get install -y --no-install-recommends postgresql-client-17
RUN pip install --no-cache-dir uv
WORKDIR /srv/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-cache
COPY backend/alembic.ini ./
COPY backend/migrations ./migrations
COPY backend/app ./app
COPY --from=screens /src/frontend/dist /srv/frontend/dist
RUN useradd --system --uid 10001 shop && mkdir /backups && chown shop /backups
USER shop
ENV PATH="/srv/backend/.venv/bin:$PATH" PYTHONUNBUFFERED=1
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
