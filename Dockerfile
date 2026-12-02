# syntax=docker/dockerfile:1
FROM python:3.12-slim AS build
WORKDIR /src
COPY pyproject.toml README.md LICENSE ./
COPY blindcheck ./blindcheck
RUN pip wheel --no-cache-dir --wheel-dir /wheels ".[queue,postgres]"

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN useradd --create-home --uid 10001 blindcheck && mkdir -p /data && chown blindcheck /data
COPY --from=build /wheels /wheels
RUN pip install --no-index --find-links=/wheels "blindcheck[queue,postgres]" && rm -rf /wheels
USER blindcheck
WORKDIR /home/blindcheck
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=4)"
CMD ["blindcheck", "serve", "--port", "8000"]
