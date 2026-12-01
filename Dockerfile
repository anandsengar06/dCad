# API + worker image (same code, different command). CadQuery/OCP wheels need a few system libs.
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglu1-mesa libxrender1 libxext6 libsm6 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY pyproject.toml ./
COPY backend ./backend
RUN pip install --no-cache-dir -e '.[geometry,server]'
COPY config ./config
COPY samples ./samples
ENV DRONECAD_CONFIG_DIR=/app/config DRONECAD_STATE_DIR=/data
EXPOSE 8000
CMD ["uvicorn", "dronecad.app.main:app_factory", "--factory", "--host", "0.0.0.0", "--port", "8000"]
