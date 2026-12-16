#!/usr/bin/env bash
# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
# ══════════════════════════════════════════════════════════════════════
# اسکریپت نصب تعاملی sanaei_bot روی یک سرور جدید Ubuntu/Debian.
# هیچ توکن/آیدی‌ای داخل این فایل نیست — همه چیز موقع اجرا از شما پرسیده می‌شود.
#
# استفاده:
#   chmod +x setup.sh
#   ./setup.sh
#
# اسکریپت idempotent است: اگر یک بار اجرا شد و دوباره اجرا کنید، مراحلی که
# قبلاً انجام شده (venv، .env موجود) را با تأیید شما دوباره انجام می‌دهد یا
# رد می‌کند؛ چیزی را بی‌اجازه بازنویسی نمی‌کند.

set -euo pipefail
umask 077  # فایل‌های ساخته‌شده (به‌خصوص .env) فقط برای مالک خوانا باشند

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

c_green() { echo -e "\033[32m$1\033[0m"; }
c_yellow() { echo -e "\033[33m$1\033[0m"; }
c_red() { echo -e "\033[31m$1\033[0m"; }

echo "════════════════════════════════════════════════════"
echo "  نصب sanaei_bot — مسیر پروژه: $PROJECT_DIR"
echo "════════════════════════════════════════════════════"

# ── ۱) بررسی پیش‌نیازها ────────────────────────────────────────────────
if ! command -v python3 >/dev/null 2>&1; then
  c_red "python3 نصب نیست. ابتدا نصبش کن: sudo apt update && sudo apt install -y python3 python3-venv python3-pip"
  exit 1
fi
PY_VER="$(python3 -c 'import sys; print(".".join(map(str, sys.version_info[:2])))')"
c_green "python3 پیدا شد (نسخه $PY_VER)"

# ── ۲) ساخت/فعال‌سازی محیط مجازی ──────────────────────────────────────
if [ ! -d "venv" ]; then
  echo "→ ساخت محیط مجازی (venv)..."
  python3 -m venv venv
else
  c_yellow "→ venv از قبل وجود دارد، رد می‌شود."
fi
# shellcheck disable=SC1091
source venv/bin/activate

echo "→ نصب وابستگی‌ها از requirements.txt (ممکن است چند دقیقه طول بکشد)..."
pip install --upgrade pip -q
pip install -r requirements.txt -q
c_green "وابستگی‌ها نصب شدند."

# ── ۳) ساخت فایل .env (تعاملی) ─────────────────────────────────────────
if [ -f ".env" ]; then
  c_yellow "→ فایل .env از قبل وجود دارد."
  read -r -p "می‌خوای بازنویسی بشه؟ (y/N): " overwrite_env
  overwrite_env="${overwrite_env:-N}"
else
  overwrite_env="y"
fi

if [[ "$overwrite_env" =~ ^[Yy]$ ]]; then
  cp .env.example .env

  echo ""
  echo "── تنظیمات ضروری ──"
  # توکن با read -s خوانده می‌شود تا روی صفحه/لاگ ترمینال دیده نشود.
  read -r -s -p "🤖 BOT_TOKEN (از @BotFather، هنگام تایپ دیده نمی‌شود): " v_bot_token
  echo ""
  read -r -p "👤 ADMIN_IDS (آیدی عددی خودت؛ چند آیدی با کاما جدا کن): " v_admin_ids

  echo ""
  echo "── تنظیمات ساب‌سرور (اختیاری — می‌تونی الان رد کنی و بعداً تو .env دستی پر کنی) ──"
  read -r -p "🌐 PUBLIC_BASE_URL (مثلاً https://sub.nightnote.top — اگه دامنه/SSL هنوز آماده نیست Enter بزن رد کن): " v_public_url
  read -r -p "🏷️ SUB_BRAND_NAME (نام برند نمایش داده‌شده در صفحه‌ی ساب) [NightNote]: " v_brand_name
  v_brand_name="${v_brand_name:-NightNote}"

  echo ""
  echo "── پرداخت کارت‌به‌کارت (اختیاری، بعداً هم از داخل ربات قابل تنظیمه) ──"
  read -r -p "💳 CARD_NUMBER (Enter برای رد کردن): " v_card_number
  read -r -p "👤 CARD_HOLDER (Enter برای رد کردن): " v_card_holder

  # جایگزینی مقادیر داخل .env (فقط خطوطی که کاربر واقعاً چیزی وارد کرده)
  # مقدارها از راه متغیر محیطی به پرل می‌رسند تا کاراکترهای خاصشان
  # (مثل } یا $) نه در دستور و نه در جایگزینی تفسیر نشوند و هیچ مقداری
  # روی صفحه چاپ نشود.
  _set_env() {
    local key="$1" val="$2"
    if [ -n "$val" ]; then
      if grep -q "^${key}=" .env; then
        SET_ENV_KEY="$key" SET_ENV_VAL="$val" \
          perl -i -pe 's/^\Q$ENV{SET_ENV_KEY}\E=.*/$ENV{SET_ENV_KEY}=$ENV{SET_ENV_VAL}/' .env
      else
        printf '%s=%s\n' "$key" "$val" >> .env
      fi
    fi
  }
  _set_env "BOT_TOKEN" "$v_bot_token"
  _set_env "ADMIN_IDS" "$v_admin_ids"
  _set_env "PUBLIC_BASE_URL" "$v_public_url"
  _set_env "SUB_BRAND_NAME" "$v_brand_name"
  _set_env "CARD_NUMBER" "$v_card_number"
  _set_env "CARD_HOLDER" "$v_card_holder"
  unset v_bot_token

  c_green "فایل .env ساخته شد. بقیه‌ی مقادیر اختیاری رو هر وقت خواستی با 'nano .env' ویرایش کن."
else
  c_yellow "→ .env دست‌نخورده باقی ماند."
fi

# ── ENCRYPTION_KEY اجباری است (ربات بدون آن بالا نمی‌آید) ────────────────
# اگر در .env نباشد یا خالی باشد، یک کلید Fernet تازه ساخته و بدون چاپ‌کردن
# روی صفحه داخل .env نوشته می‌شود. کلید موجود هرگز بازنویسی نمی‌شود، چون
# داده‌های رمزشده‌ی دیتابیس با همان کلید خوانده می‌شوند.
if ! grep -q '^ENCRYPTION_KEY=.\+' .env; then
  echo "→ ساخت ENCRYPTION_KEY (کلید رمزنگاری پسورد/توکن پنل‌ها)..."
  v_encryption_key="$(venv/bin/python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')"
  if grep -q '^ENCRYPTION_KEY=' .env; then
    SET_ENV_KEY="ENCRYPTION_KEY" SET_ENV_VAL="$v_encryption_key" \
      perl -i -pe 's/^\Q$ENV{SET_ENV_KEY}\E=.*/$ENV{SET_ENV_KEY}=$ENV{SET_ENV_VAL}/' .env
  else
    printf '%s=%s\n' "ENCRYPTION_KEY" "$v_encryption_key" >> .env
  fi
  unset v_encryption_key
  c_green "ENCRYPTION_KEY ساخته و در .env ذخیره شد (روی صفحه چاپ نشد)."
  c_yellow "⚠️ از .env یک بکاپ امن نگه دار؛ بدون این کلید، پسورد/توکن پنل‌های ذخیره‌شده قابل بازیابی نیستند."
fi
chmod 600 .env

# ── ۴) تست اجرای ربات (کوتاه، فقط برای دیدن خطای احتمالی) ─────────────
echo ""
read -r -p "می‌خوای الان یک بار ربات رو دستی تست کنیم؟ (Ctrl+C برای توقف بعد از دیدن پیام موفقیت) (y/N): " do_test
if [[ "${do_test:-N}" =~ ^[Yy]$ ]]; then
  echo "→ در حال اجرای bot.py (برای توقف Ctrl+C بزن)..."
  python bot.py || true
fi

# ── ۵) راه‌اندازی به‌عنوان سرویس systemd (اختیاری) ─────────────────────
echo ""
read -r -p "می‌خوای به‌عنوان سرویس دائمی systemd نصب بشه (پیشنهاد می‌شود)؟ (Y/n): " do_systemd
if [[ "${do_systemd:-Y}" =~ ^[Yy]$ ]]; then
  SERVICE_FILE="/etc/systemd/system/sanaei-bot.service"
  echo "→ ساخت $SERVICE_FILE ..."
  sudo bash -c "cat > $SERVICE_FILE" << SERVICEEOF
[Unit]
Description=Sanaei VPN Telegram Bot
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=${PROJECT_DIR}
ExecStart=${PROJECT_DIR}/venv/bin/python ${PROJECT_DIR}/bot.py
Restart=always
RestartSec=5
User=root
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
SERVICEEOF
  sudo systemctl daemon-reload
  sudo systemctl enable --now sanaei-bot
  c_green "سرویس sanaei-bot فعال شد. برای دیدن لاگ زنده:"
  echo "    sudo journalctl -u sanaei-bot -f"
else
  c_yellow "→ از systemd صرف‌نظر شد. هر وقت خواستی دستی اجرا کن: source venv/bin/activate && python bot.py"
fi

echo ""
echo "════════════════════════════════════════════════════"
c_green "نصب تمام شد."
echo "════════════════════════════════════════════════════"
echo ""
echo "قدم بعدی (وقتی دامنه و SSL آماده شد):"
echo "  1) apt install -y nginx certbot python3-certbot-nginx"
echo "  2) نمونه‌ی کانفیگ آماده رو ببین: cat deploy/nginx-sub.conf"
echo "  3) دامنه‌ی خودت رو جایگزین کن و به /etc/nginx/sites-available بریز، لینک بزن به sites-enabled"
echo "  4) nginx -t && systemctl reload nginx"
echo "  5) certbot --nginx -d your-domain.com"
echo "  6) تو .env مقدار PUBLIC_BASE_URL رو با https://your-domain.com پر کن"
echo "  7) sudo systemctl restart sanaei-bot"
echo ""
echo "برای افزودن پنل 3x-ui: داخل خود ربات ⚙️ پنل مدیریت ← 🖥 پنل‌ها ← ➕ افزودن پنل"
