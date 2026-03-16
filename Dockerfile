# Use official Python image with Slim footprint
FROM python:3.10-slim

# Install system utilities (FFmpeg is required for video segmentation)
RUN apt-get update && apt-get install -y \
    ffmpeg \
    git \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copy and install Python dependencies
COPY backend/requirements.txt .
RUN pip install --no-cache-dir --default-timeout=1000 --verbose -r requirements.txt

# Copy backend source code
COPY backend/ .

# Copy frontend files (as the backend serves them statically)
# Due to python paths, they sit at the same level in volume spaces
COPY frontend/ /frontend/

# Expose FastAPI listening port
EXPOSE 8000

# Execute server binding explicitly to gemini.py
CMD ["sh", "-c", "uvicorn gemini:app --host 0.0.0.0 --port ${PORT:-8000}"]
