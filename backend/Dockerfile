FROM python:3.13-slim-bookworm AS base
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

FROM base AS dependencies
COPY --from=ghcr.io/astral-sh/uv:0.13.9 /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --no-cache --no-python-downloads

FROM base AS runtime
ENV DJANGO_SETTINGS_MODULE=config.settings.production
COPY --from=dependencies /app/.venv /app/.venv
COPY apps/ apps/
COPY config/ config/
COPY manage.py ./
USER 10001:10001
EXPOSE 8000
CMD ["gunicorn", "--bind=0.0.0.0:8000", "--access-logfile=-", "--access-logformat=%(s)s %(L)s", "config.wsgi:application"]
