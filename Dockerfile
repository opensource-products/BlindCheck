FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY pyproject.toml README.md ./
COPY blindcheck ./blindcheck
RUN pip install --no-cache-dir ".[queue,postgres]"
EXPOSE 8000
CMD ["blindcheck", "serve", "--port", "8000"]
