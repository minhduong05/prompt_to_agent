FROM python:3.11-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONUTF8=1 PTA_CONVERSATION_DB_PATH=/data/conversations.sqlite3
WORKDIR /srv/pta
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt && python -m pip check \
    && mkdir -p /data && chown 10001:10001 /data
COPY app/ app/
COPY main.py .
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --retries=3 CMD ["python", "-c", "import http.client; c=http.client.HTTPConnection('127.0.0.1',8000,timeout=3); c.request('GET','/health'); exit(c.getresponse().status != 200)"]
CMD ["python", "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
