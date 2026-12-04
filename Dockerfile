FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    VOICEGUARD_DB_PATH=/app/data/voiceguard.db

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY pyproject.toml README.md SUBMISSION.md ARCHITECTURE.md run_demo.py ./
COPY src ./src
COPY tests ./tests

RUN mkdir -p /app/data

EXPOSE 8000

CMD ["uvicorn", "voiceguard.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
