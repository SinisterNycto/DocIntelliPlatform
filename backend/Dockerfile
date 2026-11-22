FROM python:3.13-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir --default-timeout=1000 -r requirements.txt

RUN useradd -m -u 1000 app

# Models are baked in so the worker never downloads them at ingest time (spike report §1):
# docling's layout + table models and the embedder.
ENV HF_HOME=/opt/hf DOCLING_ARTIFACTS_PATH=/opt/docling-models
RUN docling-tools models download layout tableformer -o /opt/docling-models \
    && python -c "from huggingface_hub import snapshot_download; snapshot_download('sentence-transformers/all-MiniLM-L6-v2')" \
    && chown -R app:app /opt/hf /opt/docling-models
# Upload volume mount point; a named volume inherits this ownership.
RUN mkdir -p /data/uploads && chown app:app /data/uploads
COPY --chown=app:app . .
USER app

ENV PYTHONPATH=/app

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
