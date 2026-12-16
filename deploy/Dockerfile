FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    TZ=Asia/Tehran

WORKDIR /app

# برای بکاپ MySQL (اختیاری) و کتابخانه‌های پایه
RUN apt-get update && apt-get install -y --no-install-recommends \
    default-mysql-client tzdata curl && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# .dockerignore جلوی ورود .env / دیتابیس / بکاپ به ایمیج را می‌گیرد
COPY . .

# اجرای غیرروت + پوشه دیتای قابل‌نوشتن برای همان کاربر
RUN useradd --system --home /app --shell /usr/sbin/nologin sanaei \
    && mkdir -p /app/data/backups \
    && chown -R sanaei:sanaei /app
USER sanaei

# وب‌سرور ساب (اگر WEB_ENABLED=true)؛ پورت از WEB_PORT
HEALTHCHECK --interval=60s --timeout=5s --start-period=30s --retries=3 \
    CMD curl -fs "http://127.0.0.1:${WEB_PORT:-8080}/" -o /dev/null || exit 1

CMD ["python", "bot.py"]
