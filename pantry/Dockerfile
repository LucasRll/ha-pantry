# Base image pinned to a Python minor version and Alpine release for reproducible builds.
FROM python:3.13-alpine3.25

RUN apk add --no-cache ca-certificates tzdata

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DATA_DIR=/data \
    PORT=8099

WORKDIR /app
COPY app/ /app/

# Runs as root on purpose: Supervisor mounts /data owned by root, and the AppArmor
# profile (apparmor.txt) restricts the process to /app (read-only), /data and the network.
CMD ["python3", "-u", "/app/server.py"]
