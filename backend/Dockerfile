FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Local embedding model for the semantic search of "Întreabă datele" (analysis/rag.py), downloaded at build
# time into a fixed folder outside /app (the `dev` service mounts the working tree over /app). At run time
# HF_HUB_OFFLINE=1: the model loads from the image and nothing is fetched (DEMO_MODE works without internet).
# Keep the default in step with settings.embed_model / .env.example; another model = rebuild + reindex.
ARG EMBED_MODEL=sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2
ENV FASTEMBED_CACHE_PATH=/opt/fastembed \
    EMBED_MODEL=${EMBED_MODEL}
RUN python -c "import os; from fastembed import TextEmbedding; TextEmbedding(os.environ['EMBED_MODEL'])" \
    && rm -rf /root/.cache
ENV HF_HUB_OFFLINE=1

COPY . .

EXPOSE 8000
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]
