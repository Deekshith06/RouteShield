FROM python:3.12-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    ROUTESHIELD_HOST=0.0.0.0 \
    PORT=7860 \
    ROUTESHIELD_PUBLIC=true \
    ROUTESHIELD_WEATHER_CACHE=/tmp/routeshield-cache/forecast-v1.sqlite3

WORKDIR /app

RUN useradd --create-home --uid 1000 user \
    && install -d -o user -g user /tmp/routeshield-cache

COPY backend/ner /app/backend/ner
COPY frontend/dist /app/frontend/dist

RUN chmod -R a+rX /app

WORKDIR /app/backend
USER user

EXPOSE 7860

CMD ["python", "-B", "-m", "ner.planner_server", "--host", "0.0.0.0", "--port", "7860", "--public"]
