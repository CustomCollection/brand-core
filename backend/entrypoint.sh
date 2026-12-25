#!/bin/bash
set -e

echo "=========================================="
echo " CustomCollection Backend - Starting Up"
echo "=========================================="

# Wait for PostgreSQL only if DB_HOST is set and not localhost (with 30s max wait)
if [ -n "$DB_HOST" ] && [ "$DB_HOST" != "localhost" ]; then
    echo "Waiting for PostgreSQL at ${DB_HOST}:${DB_PORT:-5432}..."
    MAX_RETRIES=30
    COUNT=0
    while ! nc -z "${DB_HOST}" "${DB_PORT:-5432}"; do
        COUNT=$((COUNT + 1))
        if [ "$COUNT" -ge "$MAX_RETRIES" ]; then
            echo "Warning: PostgreSQL check timed out after ${MAX_RETRIES}s. Proceeding..."
            break
        fi
        sleep 1
    done
    echo "PostgreSQL check finished."
fi

# Run database migrations
echo "Running database migrations..."
python manage.py migrate --noinput

# Collect static files
echo "Collecting static files..."
python manage.py collectstatic --noinput

# Create superuser safely using os.environ if env vars are set
if [ -n "$DJANGO_SUPERUSER_EMAIL" ] && [ -n "$DJANGO_SUPERUSER_PASSWORD" ]; then
    echo "Checking for superuser..."
    python manage.py shell -c "
import os
from django.contrib.auth import get_user_model
User = get_user_model()
email = os.environ['DJANGO_SUPERUSER_EMAIL']
if not User.objects.filter(email=email).exists():
    User.objects.create_superuser(
        email=email,
        password=os.environ['DJANGO_SUPERUSER_PASSWORD'],
        first_name=os.environ.get('DJANGO_SUPERUSER_FIRST_NAME', 'Admin'),
        last_name=os.environ.get('DJANGO_SUPERUSER_LAST_NAME', 'User')
    )
    print('Superuser created successfully.')
else:
    print('Superuser already exists.')
"
fi

# Start the server
if [ "$DJANGO_ENV" = "production" ]; then
    echo "Starting Gunicorn (production)..."
    exec gunicorn config.wsgi:application \
        --bind "0.0.0.0:${PORT:-8000}" \
        --workers "${GUNICORN_WORKERS:-1}" \
        --threads "${GUNICORN_THREADS:-4}" \
        --timeout "${GUNICORN_TIMEOUT:-120}" \
        --access-logfile - \
        --error-logfile -
else
    echo "Starting Django development server..."
    exec python manage.py runserver 0.0.0.0:8000
fi