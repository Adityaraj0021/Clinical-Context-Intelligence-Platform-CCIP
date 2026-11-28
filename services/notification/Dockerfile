FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    postgresql-client \
    && rm -rf /var/lib/apt/lists/*

# Shared library
COPY shared/ /shared/
RUN pip install --no-cache-dir /shared/

# Service dependencies
COPY services/notification/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Service code
COPY services/notification/ .

EXPOSE 8010

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8010"]

