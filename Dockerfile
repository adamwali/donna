FROM python:3.12-slim

# Git for vault sync
RUN apt-get update && apt-get install -y --no-install-recommends \
    git ca-certificates openssh-client \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install deps first for layer caching
COPY pyproject.toml ./
RUN pip install --no-cache-dir -e .

# Copy source
COPY src ./src
COPY vault_template ./vault_template
COPY scripts ./scripts

# Data dir lives on the Fly volume; just ensure it exists at boot
RUN mkdir -p /data

ENV PYTHONUNBUFFERED=1
EXPOSE 8080

CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8080"]
