#!/usr/bin/env bash
# Установка на чистый Debian 13.7 (2 ядра, 4 ГБ ОЗУ, 15 ГБ SSD).
# Запуск: sudo bash install.sh
# Либо из другого каталога: REPO_URL=https://... sudo bash install.sh
set -euo pipefail

APP_USER="${SUDO_USER:-$(whoami)}"
REPO_URL="${REPO_URL:-}"
APP_DIR="${APP_DIR:-/opt/festival-app}"
PORT="${PORT:-8000}"
OPENCODE_MODEL="${OPENCODE_MODEL:-opencode/beam-free}"
OPENCODE_FALLBACK="${OPENCODE_FALLBACK:-opencode/deepseek-v4.1-flash-free}"
# Все free-модели из ТЗ, по порядку; установщик пробует их, пока одна не ответит.
OPENCODE_MODELS="${OPENCODE_MODELS:-$OPENCODE_MODEL $OPENCODE_FALLBACK opencode/flint-40b-free opencode/glm-5.3-flash-free opencode/iceman-free opencode/inkling-2-small-free opencode/longcat-2.5-free opencode/mimo-v2.6-flash-free opencode/minimax-m3.1-flash-free opencode/nemotron-3.5-lightning-free opencode/nemotron-3.5-super-vl-free}"
OPENCODE_MAX_ATTEMPTS="${OPENCODE_MAX_ATTEMPTS:-4}"
OPENCODE_TIMEOUT="${OPENCODE_TIMEOUT:-300}"
LOG_DIR="/var/log/festival-app"

echo "[1/7] Ставим системные пакеты..."
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq python3 python3-venv python3-pip git curl ca-certificates sudo

echo "[2/7] Берём исходники..."
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [[ -f "$SCRIPT_DIR/app/main.py" ]]; then
    APP_DIR="$SCRIPT_DIR"
    if git -C "$APP_DIR" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
        if [[ "$APP_USER" != "root" ]]; then
            sudo -u "$APP_USER" git -C "$APP_DIR" pull --ff-only >/dev/null 2>&1 || echo "  pull пропущен (нет upstream или нет сети)"
        else
            git -C "$APP_DIR" pull --ff-only >/dev/null 2>&1 || echo "  pull пропущен (нет upstream или нет сети)"
        fi
    fi
else
    if [[ -z "$REPO_URL" ]]; then
        echo "ОШИБКА: не задан REPO_URL, а install.sh запущен не из репозитория" >&2
        exit 1
    fi
    rm -rf "$APP_DIR"
    git clone --depth 1 "$REPO_URL" "$APP_DIR"
fi

echo "[3/7] Виртуальное окружение и зависимости Python..."
python3 -m venv "$APP_DIR/.venv"
"$APP_DIR/.venv/bin/pip" install --disable-pip-version-check --no-cache-dir -r "$APP_DIR/requirements.txt"
mkdir -p "$APP_DIR/data" "$LOG_DIR"
chown -R "$APP_USER:$APP_USER" "$APP_DIR" "$LOG_DIR"

echo "[4/7] Ставим opencode..."
# opencode 2.x кладёт бинарник в ~/.opencode/bin, старые версии — в ~/.local/bin.
find_opencode() {
    local cand
    for cand in "$(command -v opencode 2>/dev/null || true)" \
                "$HOME/.opencode/bin/opencode" "/root/.opencode/bin/opencode" \
                "$HOME/.local/bin/opencode" "/root/.local/bin/opencode"; do
        if [[ -n "$cand" && -x "$cand" ]]; then echo "$cand"; return 0; fi
    done
    return 1
}
OPENC_BIN="$(find_opencode || true)"
if [[ -z "$OPENC_BIN" ]]; then
    curl -fsSL https://opencode.ai/install | bash
    OPENC_BIN="$(find_opencode || true)"
fi
# Копируем бинарник в /usr/local/bin, чтобы он был доступен APP_USER
# (симлинк в /root из-за прав 700 не сработает).
if [[ -n "$OPENC_BIN" && ! -x /usr/local/bin/opencode ]]; then
    install -m 755 "$OPENC_BIN" /usr/local/bin/opencode
fi
export PATH="/usr/local/bin:$PATH"
command -v opencode || { echo "ОШИБКА: opencode не установился" >&2; exit 1; }
# Конфиг кладём в домашнюю папку того пользователя, от которого пойдёт opencode run
USER_HOME="$(getent passwd "$APP_USER" | cut -d: -f6)"
mkdir -p "$USER_HOME/.config/opencode"
cat > "$USER_HOME/.config/opencode/opencode.json" <<JSON
{
  "\$schema": "https://opencode.ai/config.json",
  "model": "$OPENCODE_MODEL",
  "permissions": [
    { "action": "*", "resource": "*", "effect": "allow" },
    { "action": "skill", "resource": "*", "effect": "allow" },
    { "action": "shell", "resource": "*", "effect": "allow" }
  ]
}
JSON
chown -R "$APP_USER:$APP_USER" "$USER_HOME/.config"

echo "[5/7] Регистрируем systemd-сервис..."
SECRET="$(python3 -c 'import secrets; print(secrets.token_hex(24))')"
cat > /etc/systemd/system/festival-app.service <<SERVICE
[Unit]
Description=Festival "Naberezhnaya" (FastAPI)
After=network.target

[Service]
Type=simple
User=$APP_USER
WorkingDirectory=$APP_DIR
Environment=FESTIVAL_DB=$APP_DIR/data/app.db
Environment=FESTIVAL_SECRET=$SECRET
ExecStart=$APP_DIR/.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port $PORT
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
SERVICE
systemctl daemon-reload
systemctl enable --now festival-app

for i in $(seq 1 30); do
    if curl -fsS "http://127.0.0.1:$PORT/api/state" >/dev/null 2>&1; then break; fi
    sleep 1
done
curl -fsS "http://127.0.0.1:$PORT/api/state" || { echo "ОШИБКА: приложение не поднялось" >&2; exit 1; }
echo

echo "[6/7] Инициализируем базу и начальные данные..."
sudo -u "$APP_USER" env FESTIVAL_DB="$APP_DIR/data/app.db" \
    "$APP_DIR/.venv/bin/python" "$APP_DIR/scripts/bootstrap_demo.py"

echo "[7/7] Запускаем проверки через opencode..."
PROMPT="$(cat "$APP_DIR/scripts/opencode_prompt.txt")"
cd "$APP_DIR"
OPENCODE_RAN=0
ATTEMPT=0
for MODEL in $OPENCODE_MODELS; do
    ATTEMPT=$((ATTEMPT + 1))
    if [[ "$ATTEMPT" -gt "$OPENCODE_MAX_ATTEMPTS" ]]; then break; fi
    if timeout "$OPENCODE_TIMEOUT" sudo -u "$APP_USER" env HOME="$USER_HOME" \
        PATH="$USER_HOME/.local/bin:/usr/local/bin:$PATH" \
        opencode run --auto --model "$MODEL" "$PROMPT" > "$LOG_DIR/opencode_install.log" 2>&1; then
        echo "  opencode отработал на модели $MODEL"
        OPENCODE_RAN=1
        break
    else
        echo "  модель $MODEL не ответила за ${OPENCODE_TIMEOUT}с, пробуем запасную (лог: $LOG_DIR/opencode_install.log)"
    fi
done
if [[ "$OPENCODE_RAN" -eq 0 ]]; then
    echo "ПРЕДУПРЕЖДЕНИЕ: opencode не завершился, но приложение и база данных готовы." >&2
    tail -n 20 "$LOG_DIR/opencode_install.log" >&2 || true
fi

echo
echo "=== Готово ==="
echo "Адрес: http://<host>:$PORT"
echo "Организатор: organizer@fest.local / org12345"
echo "Посетитель:  visitor@fest.local / vis12345"
echo "Лог opencode: $LOG_DIR/opencode_install.log"
echo "Лог сервера: journalctl -u festival-app -f"
