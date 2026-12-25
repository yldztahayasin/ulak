FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# DejaVu: Unicode TTF for PDF reports (Turkish ğ/ş/ı/İ are not in the PDF base-14 fonts)
RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

# /data/media (local video copies), /satscenes (Sentinel-2 scenes): a fresh named volume takes this owner from the image
RUN useradd --create-home --uid 10001 stratos && chown -R stratos /app \
    && mkdir -p /data/media/videos /satscenes && chown -R stratos /data/media /satscenes
USER stratos

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
