# Using Python 3.10 slim as base
FROM python:3.10-slim

# Install system dependencies required for dlib and psycopg2 with apt cache
RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    --mount=type=cache,target=/var/lib/apt,sharing=locked \
    apt-get update && apt-get install -y build-essential cmake libopenblas-dev liblapack-dev libx11-dev libgtk-3-dev libpq-dev

WORKDIR /app

# Install uv for fast package management
RUN pip install uv

# Pre-install heavy & slow dependencies first so they remain cached separately
RUN --mount=type=cache,target=/root/.cache/uv \
    uv pip install --system dlib-bin && \
    uv pip install --system torch face_recognition sentence-transformers easyocr

# Copy requirements for the remaining dependencies
COPY requirements.txt .

# Set Full access to /app
RUN chmod -R 777 /app

# Install remaining dependencies and celery/redis with build cache
RUN --mount=type=cache,target=/root/.cache/uv \
    uv pip install --system -r requirements.txt && \
    uv pip install --system celery redis

# Copy the rest of the application
COPY . .

# Expose FastAPI port
EXPOSE 8000

# Command to run the application using uvicorn
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload"]
