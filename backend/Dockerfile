FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 NER_DATA_DIR=/data
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 ca-certificates \
  && rm -rf /var/lib/apt/lists/* \
  && useradd --create-home --uid 10001 ner && install -d -o ner -g ner /data /app/cache
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY --chown=ner:ner ner ./ner
USER ner
CMD ["uvicorn", "ner.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
