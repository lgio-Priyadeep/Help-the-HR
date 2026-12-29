FROM python:3.12-slim
WORKDIR /service
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
RUN pip install --no-cache-dir --timeout 120 mcp==1.30.0 && pip check
RUN pip install --no-cache-dir --timeout 120 faster-whisper==1.2.1 && pip check
RUN pip install --no-cache-dir Pillow==11.3.0 && pip check
COPY app/ app/
COPY mcp_server/ mcp_server/
COPY db/ db/
COPY tests/ tests/
COPY _tools/import_policy.py _tools/
COPY policies/ policies/
USER 10001
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-access-log"]
