# bookworm (Debian 12) — Playwright 1.49 tizim paketlari aynan shu versiya uchun
FROM python:3.11-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    AUTO_INSTALL_BROWSER=0 \
    LOW_BANDWIDTH=1 \
    DATA_DIR=/data

WORKDIR /app

# Tizim paketlari + Python kutubxonalari
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/*

COPY . .

RUN mkdir -p /data
# Eslatma: Railway docker VOLUME yo'riqnomasini qabul qilmaydi — /data ga volume
# hosting panelidan ulanadi (Railway: Volume mount /data; Render: Disk mount /data).

# 8080 — Render PORT ni o'zi beradi (odatda 10000); boshqa hostlarda 8080 ishlatiladi
EXPOSE 8080

CMD ["python", "bot.py"]
