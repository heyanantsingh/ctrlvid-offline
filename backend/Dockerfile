FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app/backend

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# The language model, with only what's needed to get it, so that changing
# anything else doesn't download it again.
COPY app/services/embeddings.py app/services/
COPY scripts/download_model.py scripts/
RUN python -m scripts.download_model

COPY . .

RUN useradd --create-home ctrlvid && install -d -m 700 -o ctrlvid /data
USER ctrlvid
ENV DATA_DIR=/data

EXPOSE 8000
# "exec" lets Docker stop it properly.
CMD ["sh", "-c", "python -m alembic upgrade head && exec python -m uvicorn app.main:app --host 0.0.0.0 --port 8000"]
