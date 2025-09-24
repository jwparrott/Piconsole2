#!/usr/bin/env bash
set -euo pipefail

echo "[*] Enabling Raspberry Pi UART..."
sudo raspi-config nonint do_serial 2   # disable login shell over serial, enable serial HW
echo "[*] Ensuring enable_uart=1 in /boot/firmware/config.txt or /boot/config.txt"
CFG="/boot/firmware/config.txt"
if [ ! -f "$CFG" ]; then CFG="/boot/config.txt"; fi
if ! grep -q "^enable_uart=1" "$CFG"; then
  echo "enable_uart=1" | sudo tee -a "$CFG" >/dev/null
fi

echo "[*] Installing Python dependencies..."
python3 -m pip install --user -r requirements.txt || pip3 install --user -r requirements.txt

echo "[*] Creating systemd service (pico-terminal.service)..."
SERVICE_PATH="$HOME/.config/systemd/user"
mkdir -p "$SERVICE_PATH"
cat > "$SERVICE_PATH/pico-terminal.service" <<'UNIT'
[Unit]
Description=Pico 1602 Terminal Bridge
After=network.target

[Service]
ExecStart=%h/.local/bin/python3 %h/pico_1602_terminal_pack/terminal_bridge.py
Environment=PICO_SERIAL=/dev/serial0
Restart=always

[Install]
WantedBy=default.target
UNIT

systemctl --user daemon-reload
systemctl --user enable --now pico-terminal.service || true

echo ""
echo "Done! If you changed files location, edit the service to point to terminal_bridge.py."
echo "Reboot if UART settings changed."
