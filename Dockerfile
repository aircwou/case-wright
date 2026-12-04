FROM python:3.13-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

COPY requirements.lock .
RUN pip install --no-cache-dir --require-hashes -r requirements.lock

COPY backend ./backend
COPY frontend ./frontend
COPY docs ./docs

# Run as an unprivileged user that can write only to the data folder.
RUN useradd --system --uid 10001 --no-create-home casewright \
    && mkdir -p /app/data && chown casewright /app/data
USER casewright

EXPOSE 8000
# Hosts such as Render set PORT. Run exactly one process: the scheduler and case writing live in it.
# Forwarded client addresses are handled by the app (CASEWRIGHT_TRUSTED_PROXY_HOPS), not by uvicorn.
CMD ["sh", "-c", "exec uvicorn backend.app:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --no-proxy-headers"]
