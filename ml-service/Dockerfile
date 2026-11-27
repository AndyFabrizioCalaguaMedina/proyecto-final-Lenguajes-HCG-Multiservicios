FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY scripts ./scripts
# El modelo inicial (sintético) se entrena al construir la imagen: el servicio arranca al instante
RUN mkdir -p models && python -m scripts.entrenar > /dev/null && useradd -m ml && chown -R ml /srv
USER ml
EXPOSE 8000
# Render inyecta $PORT; en local usa 8000
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
