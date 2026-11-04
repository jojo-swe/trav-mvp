# Trav MVP – en image för GUI, schemalagd körning och bottar.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=Europe/Stockholm

RUN apt-get update \
 && apt-get install -y --no-install-recommends tzdata libxml2-utils \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN useradd --create-home --uid 1000 trav && chown -R trav:trav /app
USER trav

EXPOSE 8501
HEALTHCHECK --interval=60s --timeout=5s --start-period=60s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8501/_stcore/health', timeout=4)" || exit 1

CMD ["streamlit", "run", "scripts/gui.py", "--server.address=0.0.0.0", "--server.port=8501"]
