FROM python:3.12-slim

WORKDIR /app

# System dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq-dev curl \
    && rm -rf /var/lib/apt/lists/*

# Install shared library first (cacheable layer)
COPY shared/ /shared/
RUN pip install --no-cache-dir /shared/

# Install service dependencies
COPY services/auth/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy service code
COPY services/auth/app/ ./app/
COPY services/auth/alembic/ ./alembic/
COPY services/auth/alembic.ini ./alembic.ini

EXPOSE 8001

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8001", "--workers", "2"]
