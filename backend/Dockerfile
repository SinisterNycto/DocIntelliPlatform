FROM python:3.13.18-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    curl \
    && rm -rf /var/lib/apt/lists/*

# The lock (generated from requirements.txt, see its header) pins every package for linux amd64 and
# arm64; --no-deps keeps anything unlocked out, and pip check fails the build if the lock is incomplete.
COPY requirements.lock .
RUN pip install --no-cache-dir --default-timeout=1000 --no-deps -r requirements.lock && pip check

RUN useradd -m -u 1000 app

# Models are baked in so the worker never downloads them at ingest time (spike report §1):
# docling's layout + table models and the embedder (kept as its own layer: it is large).
# Xet downloads stall on slow links; the plain HTTP download resumes. Retried: the Hub link can drop,
# and a retry skips the files already fetched.
ENV HF_HOME=/opt/hf DOCLING_ARTIFACTS_PATH=/opt/docling-models
ENV HF_HUB_DISABLE_XET=1
RUN for attempt in 1 2 3 4 5; do \
      docling-tools models download layout tableformer -o /opt/docling-models \
      && python -c "from huggingface_hub import snapshot_download; snapshot_download('sentence-transformers/all-MiniLM-L6-v2')" \
      && break; \
      [ "$attempt" = 5 ] && exit 1; sleep 5; \
    done \
    && chown -R app:app /opt/hf /opt/docling-models
# The reranker (RERANKER_MODEL in app/core/config.py). Retried: the Hub link can drop.
RUN for attempt in 1 2 3 4 5; do \
      python -c "from huggingface_hub import snapshot_download; snapshot_download('cross-encoder/ms-marco-MiniLM-L-6-v2', allow_patterns=['*.json', '*.txt', 'model.safetensors'])" && break; \
      [ "$attempt" = 5 ] && exit 1; sleep 5; \
    done \
    && chown -R app:app /opt/hf
# Every model is baked in above, so start-up never contacts the Hub. An EMBEDDER_MODEL other than the
# default is not in the image: run it with HF_HUB_OFFLINE=0 so it can be downloaded.
ENV HF_HUB_OFFLINE=1
# Upload volume mount point; a named volume inherits this ownership.
RUN mkdir -p /data/uploads && chown app:app /data/uploads
COPY --chown=app:app . .
USER app

ENV PYTHONPATH=/app

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
