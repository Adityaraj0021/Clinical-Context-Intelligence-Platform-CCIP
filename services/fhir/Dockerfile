FROM python:3.11-slim

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    postgresql-client \
    tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*

# Copy shared library
COPY shared/ /shared/
RUN pip install --no-cache-dir /shared/

# Copy service requirements and install
COPY services/fhir/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy service code
COPY services/fhir/ .

# Expose port
EXPOSE 8004

# Run with uvicorn
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8004"]
