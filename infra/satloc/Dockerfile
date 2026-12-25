# Satellite image localisation (CPU). EarthLoc weights and the tile archive are NOT in the image: they are mounted
# read-only. The matcher weights (DISK, LightGlue: Apache-2.0) are baked in, so the running service needs no network.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 TORCH_HOME=/opt/torch

# The service runs on the CPU. For the one-off world index (index.py) build with
#   --build-arg TORCH_INDEX=https://download.pytorch.org/whl/cu126
ARG TORCH_INDEX=https://download.pytorch.org/whl/cpu

WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir --index-url $TORCH_INDEX torch==2.7.1 torchvision==0.22.1 \
 && pip install --no-cache-dir -r requirements.txt
RUN python -c "import kornia.feature as KF; KF.DISK.from_pretrained('depth'); KF.LightGlue('disk')"

# rasterio's wheel needs the system expat
RUN apt-get update && apt-get install -y --no-install-recommends libexpat1 && rm -rf /var/lib/apt/lists/*

COPY net.py match.py index.py server.py ./
RUN useradd --system --uid 10001 satloc && chown -R satloc /srv && chmod -R a+rX /opt/torch
USER satloc

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://localhost:8000/health').status==200 else 1)"
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
