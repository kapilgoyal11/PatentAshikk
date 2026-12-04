# PatentAshikk in a container: the review screen, the run command and the tests.
# Owner: Siddharth. Setup and use: docs/docker.md.
#
# Build:  docker build -t patentscout .
# Run:    docker compose up         (review screen on http://localhost:8501)
#
# The patent collection, the search index and saved cases are not in the image.
# They stay in DATA_DIR on your machine and are mounted at /data (CLAUDE.md
# section 9). Settings and the API key come from your .env at run time, never
# at build time.

ARG BASE_IMAGE=python:3.11-slim
FROM ${BASE_IMAGE}

# CPU-only PyTorch for the local embedding model: the default Linux wheel on
# x86_64 also pulls about 3 GB of GPU libraries the search never uses.
ARG TORCH_INDEX_URL=https://download.pytorch.org/whl/cpu
ARG TORCH_VERSION=2.15.0
# 1 downloads the embedding model into the image, so search works offline.
# 0 skips it (the model then downloads on the first new case).
ARG PRELOAD_EMBEDDING_MODEL=1

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HF_HOME=/opt/hf-cache \
    DATA_DIR=/data

WORKDIR /app

# Falls back to PyPI if the CPU index has no wheel of this version for this
# machine (on arm64, the PyPI wheel is CPU-only anyway).
RUN pip install --index-url "${TORCH_INDEX_URL}" "torch==${TORCH_VERSION}" \
    || pip install "torch==${TORCH_VERSION}"
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

RUN if [ "${PRELOAD_EMBEDDING_MODEL}" = "1" ]; then \
        python -c "from patentscout.config import load_config; \
from sentence_transformers import SentenceTransformer; \
SentenceTransformer(load_config().embedding_model)"; \
    fi \
    && useradd --create-home --uid 1000 patentscout \
    && mkdir -p /data "${HF_HOME}" \
    && chown -R patentscout /data "${HF_HOME}"

USER patentscout
VOLUME ["/data"]
EXPOSE 8501

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8501/_stcore/health')"

CMD ["python", "-m", "streamlit", "run", "patentscout/review/app.py", \
     "--server.address=0.0.0.0", "--server.port=8501", "--server.headless=true", \
     "--browser.gatherUsageStats=false", "--client.toolbarMode=minimal"]
