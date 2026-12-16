#!/usr/bin/env bash
# ══════════════════════════════════════════════════════════════════════
# 🔷  NightNote VPN Bot — نصب یک‌خطی روی سرور خام Ubuntu/Debian
#     ساخته‌شده توسط کانال تلگرام @NightNote_official
#
# استفاده (روی سرور، با کاربر root یا sudo):
#   bash <(curl -Ls https://raw.githubusercontent.com/parhamgame13-code/nightnote-sanaei-bot/main/install.sh)
#
# اسکریپت: پیش‌نیازها را با apt نصب می‌کند، سورس را در
# /opt/nightnote-sanaei-bot کلون/به‌روز می‌کند و بعد setup.sh تعاملی را
# اجرا می‌کند (توکن و آیدی ادمین موقع اجرا پرسیده می‌شود؛ هیچ سکرتی
# داخل این فایل یا ریپو نیست).
#
# متغیرهای اختیاری:
#   INSTALL_DIR=/path   مسیر نصب (پیش‌فرض /opt/nightnote-sanaei-bot)
#   REPO_URL=https://…  آدرس ریپو (پیش‌فرض ریپوی رسمی NightNote)
#   BRANCH=main         برنچ موردنظر
# ══════════════════════════════════════════════════════════════════════

set -euo pipefail

REPO_URL="${REPO_URL:-https://github.com/parhamgame13-code/nightnote-sanaei-bot.git}"
BRANCH="${BRANCH:-main}"
INSTALL_DIR="${INSTALL_DIR:-/opt/nightnote-sanaei-bot}"

c_green() { echo -e "\033[32m$1\033[0m"; }
c_yellow() { echo -e "\033[33m$1\033[0m"; }
c_red() { echo -e "\033[31m$1\033[0m"; }

echo "════════════════════════════════════════════════════"
echo "  نصب NightNote VPN Bot (ربات فروش سنایی)"
echo "  مسیر نصب: $INSTALL_DIR"
echo "════════════════════════════════════════════════════"

# ── ۱) دسترسی root/sudo ────────────────────────────────────────────────
SUDO=""
if [ "$(id -u)" -ne 0 ]; then
  if command -v sudo >/dev/null 2>&1; then
    SUDO="sudo"
  else
    c_red "این اسکریپت به root یا sudo نیاز دارد. با کاربر root اجرا کن."
    exit 1
  fi
fi

# ── ۲) پیش‌نیازها ──────────────────────────────────────────────────────
if command -v apt-get >/dev/null 2>&1; then
  echo "→ نصب پیش‌نیازها (git, python3, venv)..."
  $SUDO apt-get update -qq
  DEBIAN_FRONTEND=noninteractive $SUDO apt-get install -y -qq \
    git curl ca-certificates python3 python3-venv python3-pip >/dev/null
  c_green "پیش‌نیازها آماده‌اند."
else
  c_yellow "apt پیدا نشد؛ فرض می‌کنیم git و python3 از قبل نصب‌اند."
fi

for cmd in git python3; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    c_red "$cmd نصب نیست و نتوانستیم نصبش کنیم. دستی نصبش کن و دوباره اجرا کن."
    exit 1
  fi
done

PY_OK="$(python3 -c 'import sys; print(1 if sys.version_info >= (3, 11) else 0)')"
if [ "$PY_OK" != "1" ]; then
  c_red "Python 3.11 یا بالاتر لازم است (نسخه فعلی: $(python3 --version 2>&1))."
  c_red "Ubuntu 24.04 LTS پیشنهاد می‌شود."
  exit 1
fi

# ── ۳) گرفتن/به‌روز کردن سورس ──────────────────────────────────────────
if [ -d "$INSTALL_DIR/.git" ]; then
  echo "→ نصب قبلی پیدا شد؛ به‌روزرسانی از ریپو..."
  git -C "$INSTALL_DIR" fetch --quiet origin "$BRANCH"
  git -C "$INSTALL_DIR" checkout --quiet "$BRANCH"
  git -C "$INSTALL_DIR" pull --quiet --ff-only origin "$BRANCH"
  c_green "سورس به‌روز شد."
elif [ -e "$INSTALL_DIR" ] && [ -n "$(ls -A "$INSTALL_DIR" 2>/dev/null)" ]; then
  c_red "مسیر $INSTALL_DIR از قبل وجود دارد و ریپوی گیت نیست."
  c_red "یا خالی‌اش کن یا با INSTALL_DIR=/مسیر/دیگر دوباره اجرا کن."
  exit 1
else
  echo "→ دانلود سورس از گیت‌هاب..."
  $SUDO mkdir -p "$(dirname "$INSTALL_DIR")"
  if [ -n "$SUDO" ]; then
    $SUDO git clone --quiet --branch "$BRANCH" "$REPO_URL" "$INSTALL_DIR"
    $SUDO chown -R "$(id -un)" "$INSTALL_DIR"
  else
    git clone --quiet --branch "$BRANCH" "$REPO_URL" "$INSTALL_DIR"
  fi
  c_green "سورس دانلود شد."
fi

# ── ۴) اجرای نصب تعاملی ────────────────────────────────────────────────
cd "$INSTALL_DIR"
chmod +x setup.sh
echo ""
echo "→ ادامه نصب با setup.sh (توکن ربات و آیدی ادمین پرسیده می‌شود)..."
echo ""
# وقتی اسکریپت با curl | bash اجرا شده، stdin خود اسکریپت است؛
# پرسش‌های تعاملی باید از ترمینال خوانده شوند.
if [ -t 0 ]; then
  exec bash setup.sh
else
  exec bash setup.sh </dev/tty
fi
