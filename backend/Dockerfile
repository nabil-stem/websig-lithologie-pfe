FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
# rasterio's manylinux wheel links against the system expat library (absent from -slim).
RUN apt-get update \
    && apt-get install -y --no-install-recommends libexpat1 \
    && rm -rf /var/lib/apt/lists/*
# rasterio / pyproj / netCDF4 / h5py wheels bundle GDAL, PROJ, HDF5 — no system GDAL needed.
COPY pyproject.toml ./
COPY app ./app
COPY geocore ./geocore
RUN pip install --upgrade pip && pip install .
RUN useradd --create-home --uid 1000 websig && mkdir -p /data/jobs && chown -R websig /data
USER websig
ENV WEBSIG_DATA_DIR=/data
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
