#!/bin/sh

set -e

echo "Waiting for postgres..."

while ! nc -z postgres 5432; do
  sleep 1
done

echo "Running migrations..."

uv run alembic upgrade head

exec "$@"