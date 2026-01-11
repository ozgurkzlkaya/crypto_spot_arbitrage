# Multi-stage Docker build for Arbitrage Bot
FROM python:3.12-slim as base

# Build arguments
ARG ENVIRONMENT=production

# Set environment variables
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    ENVIRONMENT=${ENVIRONMENT}

# Install system dependencies
RUN apt-get update && apt-get install -y \
    gcc \
    g++ \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Create app directory
WORKDIR /app

# Copy requirements first for better caching
COPY requirements.txt .

# Install Python dependencies
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY src/ ./src/
COPY entry_points/ ./entry_points/
COPY scripts/ ./scripts/
COPY frontend/ ./frontend/
COPY config.yaml ./config.yaml
COPY env.example ./env.example

# Create logs and data directories
RUN mkdir -p /app/logs /app/data

# Create non-root user
RUN useradd --create-home --shell /bin/bash arbitrage && \
    chown -R arbitrage:arbitrage /app

USER arbitrage

# Expose ports
EXPOSE 8081 9090

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD curl -f http://localhost:8081/health || exit 1

# Default command (production)
CMD ["python", "entry_points/run_controller.py"]

# Development stage
FROM base as development

USER root
RUN apt-get update && apt-get install -y \
    vim \
    htop \
    && rm -rf /var/lib/apt/lists/*

# Install development dependencies if exists
COPY requirements-dev.txt* ./
RUN if [ -f requirements-dev.txt ]; then pip install --no-cache-dir -r requirements-dev.txt; fi

USER arbitrage

# Override command for development (with hot reload if using uvicorn)
CMD ["python", "entry_points/run_controller.py"]
