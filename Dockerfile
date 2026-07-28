# CPTS web application image
FROM python:3.11-slim

# Don't write .pyc files; flush stdout/stderr immediately so logs stream live.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Install Python dependencies first so this layer caches across code changes.
COPY app/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy the application source.
COPY app/ .

# Make the entrypoint executable (in case the host stripped the bit).
RUN chmod +x entrypoint.sh

EXPOSE 5000

ENTRYPOINT ["./entrypoint.sh"]
