FROM mcr.microsoft.com/playwright/python:v1.65.3-noble

WORKDIR /app
COPY backend/ /app/backend/
WORKDIR /app/backend

RUN pip install --no-cache-dir -r requirements.txt

EXPOSE 8000
CMD ["sh", "-c", "[ -f /app/data/demo/rivalwatch-demo.db ] || python -m rivalwatch.demo.seed & exec uvicorn rivalwatch.api:create_app --factory --host 0.0.0.0 --port ${PORT:-8000}"]
