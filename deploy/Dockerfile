FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    TZ=Asia/Tehran

WORKDIR /app

# برای بکاپ MySQL (اختیاری) و کتابخانه‌های پایه
RUN apt-get update && apt-get install -y --no-install-recommends \
    default-mysql-client tzdata && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# پوشه دیتابیس sqlite
RUN mkdir -p /app/data

CMD ["python", "bot.py"]
