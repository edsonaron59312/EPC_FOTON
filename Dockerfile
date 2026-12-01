FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq-dev gcc && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py epc_catalogo_utils.py epc_agente_ia.py ./
COPY templates/ ./templates/
COPY static/ ./static/

ENV PORT=7860
EXPOSE 7860

CMD ["python", "app.py"]
