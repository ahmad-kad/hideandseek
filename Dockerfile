FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOST=0.0.0.0 \
    PORT=8000 \
    HIDESEEK_DOCKER=1 \
    HIDESEEK_ADMIN_PORT=8001 \
    HIDESEEK_DB=/data/hideseek.db

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --uid 10001 --user-group --no-create-home --shell /usr/sbin/nologin hideseek \
    && mkdir /data \
    && chown hideseek:hideseek /data

COPY requirements-docker.txt .
RUN pip install --no-cache-dir -r requirements-docker.txt

COPY hideseek ./hideseek
COPY web/dist ./web/dist
COPY docker/entrypoint.py /entrypoint.py

EXPOSE 8000 8001

# Root only long enough to hand the mounted game data to the unprivileged user.
ENTRYPOINT ["python", "/entrypoint.py"]
