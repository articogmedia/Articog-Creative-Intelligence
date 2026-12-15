FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HOME=/home/articog \
    HF_HOME=/model-cache/huggingface \
    PADDLE_PDX_CACHE_HOME=/model-cache/paddlex

RUN apt-get update \
    && apt-get install --no-install-recommends -y \
        ffmpeg \
        libgl1 \
        libglib2.0-0 \
        libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system articog \
    && useradd --system --gid articog --create-home --home-dir /home/articog articog \
    && mkdir -p /data /var/lib/articog/private_assets /model-cache \
    && chown -R articog:articog /data /var/lib/articog /model-cache /home/articog

WORKDIR /app
COPY requirements.txt ./
RUN python -m pip install --upgrade pip \
    && python -m pip install -r requirements.txt
COPY --chown=articog:articog app ./app

USER articog
EXPOSE 8000
