#!/usr/bin/env bash
# Autonomous installer for «Система управления фестивалем»
# Target: clean Debian 13.7 (2 cores, 4 GB RAM, 15 GB SSD), sudo with apt access.
# Usage: sudo bash install.sh   (or: REPO_URL=https://... sudo bash install.sh)
set -euo pipefail

APP_USER="${SUDO_USER:-$(whoami)}"
REPO_URL="${REPO_URL:-}"
APP_DIR="${APP_DIR:-/opt/festival-app}"
PORT="${PORT:-8000}"
OPENCODE_MODEL="${OPENCODE_MODEL:-opencode/beam-free}"
OPENCODE_FALLBACK="${OPENCODE_FALLBACK:-opencode/deepseek-v4.1-flash-free}"
LOG_DIR="/var/log/festival-app"

echo "=== [1/7] Installing system packages ==="
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq python3 python3-venv python3-pip git curl ca-certificates sudo

echo "=== [2/7] Obtaining source code ==="
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [[ -f "$SCRIPT_DIR/app/main.py" ]]; then
    # Running from an already cloned repository
    APP_DIR="$SCRIPT_DIR"
    if git -C "$APP_DIR" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
        git -C "$APP_DIR" pull --ff-only >/dev/null 2>&1 || echo "Git pull skipped (offline or no upstream)."
    fi
else
    if [[ -z "$REPO_URL" ]]; then
        echo "ERROR: REPO_URL is not set and install.sh is not run from the repository." >&2
        exit 1
    fi
    rm -rf "$APP_DIR"
    git clone --depth 1 "$REPO_URL" "$APP_DIR"
fi

echo "=== [3/7] Creating Python virtual environment and installing dependencies ==="
python3 -m venv "$APP_DIR/.venv"
"$APP_DIR/.venv/bin/pip" install --disable-pip-version-check --no-cache-dir -r "$APP_DIR/requirements.txt"
mkdir -p "$APP_DIR/data" "$LOG_DIR"
chown -R "$APP_USER:$APP_USER" "$APP_DIR" "$LOG_DIR"

echo "=== [4/7] Installing and configuring opencode CLI ==="
if ! command -v opencode >/dev/null 2>&1; then
    curl -fsSL https://opencode.ai/install | bash
fi
export PATH="$HOME/.local/bin:/usr/local/bin:$PATH"
if [[ -f "$HOME/.local/bin/opencode" ]] && ! command -v opencode >/dev/null 2>&1; then
    ln -sf "$HOME/.local/bin/opencode" /usr/local/bin/opencode
fi
command -v opencode || { echo "ERROR: opencode was not installed" >&2; exit 1; }
# Allow non-interactive opencode CLI execution for the installer user
mkdir -p "$HOME/.config/opencode"
cat > "$HOME/.config/opencode/opencode.json" <<'JSON'
{
  "$schema": "https://opencode.ai/config.json",
  "model": "opencode/beam-free",
  "permissions": [
    { "action": "skill", "resource": "*", "effect": "allow" },
    { "action": "bash", "resource": "*", "effect": "allow" }
  ]
}
JSON
chown -R "$APP_USER:$APP_USER" "$HOME/.config/opencode"

echo "=== [5/7] Installing systemd service ==="
SECRET="$(python3 -c 'import secrets; print(secrets.token_hex(24))')"
cat > /etc/systemd/system/festival-app.service <<SERVICE
[Unit]
Description=Festival Management System (FastAPI)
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
curl -fsS "http://127.0.0.1:$PORT/api/state" || { echo "ERROR: application did not start" >&2; exit 1; }

echo "=== [6/7] Bootstrapping demo data (deterministic) ==="
sudo -u "$APP_USER" env FESTIVAL_DB="$APP_DIR/data/app.db" \
    "$APP_DIR/.venv/bin/python" "$APP_DIR/scripts/bootstrap_demo.py"

echo "=== [7/7] Running opencode CLI for AI-agent operations ==="
PROMPT="$(cat "$APP_DIR/scripts/opencode_prompt.txt")"
cd "$APP_DIR"
OPENCODE_RAN=0
for MODEL in "$OPENCODE_MODEL" "$OPENCODE_FALLBACK"; do
    if sudo -u "$APP_USER" env PATH="$HOME/.local/bin:/usr/local/bin:$PATH" \
        opencode run --model "$MODEL" "$PROMPT" > "$LOG_DIR/opencode_install.log" 2>&1; then
        echo "opencode completed with model $MODEL"
        OPENCODE_RAN=1
        break
    else
        echo "opencode with $MODEL failed, trying fallback (see $LOG_DIR/opencode_install.log)"
    fi
done
if [[ "$OPENCODE_RAN" -eq 0 ]]; then
    echo "WARNING: opencode CLI did not complete; application and demo data are still operational." >&2
    tail -n 20 "$LOG_DIR/opencode_install.log" >&2 || true
fi

echo
echo "=== Installation finished ==="
echo "URL: http://<host>:$PORT"
echo "Organizer: organizer@fest.local / org12345"
echo "Visitor:   visitor@fest.local / vis12345"
echo "OpenCode log: $LOG_DIR/opencode_install.log"
echo "Application log: journalctl -u festival-app -f"
