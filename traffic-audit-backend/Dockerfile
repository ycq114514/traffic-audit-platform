FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY pyproject.toml requirements.lock ./
RUN pip install --no-cache-dir -r requirements.lock
COPY . .
RUN pip install --no-deps . && useradd --uid 10001 --create-home audit && mkdir -p /app/data && chown audit:audit /app/data
USER audit
EXPOSE 8000
CMD ["uvicorn", "audit_backend.main:app_factory", "--factory", "--host", "0.0.0.0", "--port", "8000"]
