FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    TZ=America/Sao_Paulo

WORKDIR /app

COPY shopee_automation.py ./
COPY requirements.txt ./

# Somente biblioteca padrão: nada para instalar, mas mantemos o passo
# para facilitar futuras dependências.
RUN pip install --no-cache-dir -r requirements.txt \
    && mkdir -p /app/data /app/output

# Roda como usuário sem privilégios
RUN useradd --create-home appuser && chown -R appuser:appuser /app
USER appuser

VOLUME ["/app/data", "/app/output"]

# Loop contínuo (intervalo configurável via INTERVAL_SECONDS no .env)
CMD ["python3", "shopee_automation.py", "--loop"]
