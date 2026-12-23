# Base image pinned to a Python minor version and Debian release for reproducible builds.
# Debian instead of Alpine because onnxruntime has no packages for Alpine.
FROM python:3.13-slim-trixie

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DATA_DIR=/data \
    PORT=8099 \
    ORT_DISABLE_TELEMETRY=1

COPY requirements.txt /tmp/
RUN pip install --no-cache-dir --no-compile --only-binary=:all: -r /tmp/requirements.txt && rm /tmp/requirements.txt

WORKDIR /app
COPY app/ /app/

# Runs as root on purpose: Supervisor mounts /data owned by root, and the AppArmor
# profile (apparmor.txt) restricts the process to /app (read-only), /data and the network.
CMD ["python3", "-u", "/app/server.py"]
