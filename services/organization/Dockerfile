FROM python:3.11-slim

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    postgresql-client \
    && rm -rf /var/lib/apt/lists/*

# Copy shared library
COPY shared/ /shared/
RUN pip install --no-cache-dir /shared/

# Copy service requirements and install
COPY services/organization/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy service code
COPY services/organization/ .

# Expose port
EXPOSE 8003

# Run with uvicorn
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8003"]
