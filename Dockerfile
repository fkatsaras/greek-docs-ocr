FROM python:3.12-slim-bookworm

# TESSDATA=standard uses Debian's Greek/English models (what the benchmark in
# the README was measured with). TESSDATA=best downloads the slower
# "tessdata_best" models from GitHub; measure both on your own documents with
# scripts/benchmark.py before switching.
ARG TESSDATA=standard

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATA_DIR=/data \
    HOST=0.0.0.0 \
    PORT=8000

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      tesseract-ocr tesseract-ocr-ell tesseract-ocr-eng tesseract-ocr-osd \
      libglib2.0-0 curl ca-certificates \
 && rm -rf /var/lib/apt/lists/*

RUN if [ "$TESSDATA" = "best" ]; then \
      mkdir -p /opt/tessdata_best && \
      for l in ell eng osd; do \
        curl -fsSL -o /opt/tessdata_best/$l.traineddata \
          https://github.com/tesseract-ocr/tessdata_best/raw/main/$l.traineddata || \
        cp /usr/share/tesseract-ocr/5/tessdata/$l.traineddata /opt/tessdata_best/; \
      done; \
    fi
# To use them, also set TESSDATA_DIR=/opt/tessdata_best (see docker-compose.yml).

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY scripts ./scripts
COPY run.py .

EXPOSE 8000
VOLUME ["/data"]
HEALTHCHECK --interval=30s --timeout=5s CMD curl -fs http://localhost:8000/api/health || exit 1
CMD ["python", "run.py"]
