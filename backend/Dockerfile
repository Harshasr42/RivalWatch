FROM mcr.microsoft.com/playwright/python:v1.65.3-noble

WORKDIR /app
COPY backend/ /app/backend/
WORKDIR /app/backend

RUN pip install --no-cache-dir -r requirements.txt
# The demo workspace is fully offline and deterministic: build it into the image so no Chromium starts at boot
# (free instances have 512 MB and no persistent disk, so seeding at runtime re-ran on every boot).
RUN python -m rivalwatch.demo.seed

EXPOSE 8000
CMD ["sh", "-c", "exec uvicorn rivalwatch.api:create_app --factory --host 0.0.0.0 --port ${PORT:-8000}"]
