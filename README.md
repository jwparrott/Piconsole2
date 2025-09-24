# Pico 1602 Terminal (HD44780 + Analog Buttons) → Raspberry Pi 3B

This project turns a Raspberry Pi Pico + 16×2 LCD (HD44780 controller) + analog keypad (HW‑555/1602 keypad‑style ladder) into a tiny scrollable window onto a full 80×24 shell running on a Raspberry Pi 3B. The Pico mirrors the terminal screen, lets you pan the 16×2 viewport with the D‑pad, and sends a few editing keys (Enter, Backspace, Tab) via button holds/clicks.

## Features
- 4‑bit parallel HD44780 driver (RS/E/D4..D7) with clean MicroPython.
- Analog button ladder on ADC0 with debounced press/hold.
- Viewport over an **80×24** buffer (the Pi maintains a true VT100 emulated screen using `pyte`).
- Short press: **Up/Down/Left/Right** = pan the viewport.
- Short press: **Select** = Enter key to the shell.
- Hold **Left** = Backspace. Hold **Right** = Tab.
- Chord **Left+Right** quickly = request a full screen refresh (in case of noise).
- Long‑hold **Select** shows the raw ADC value on LCD to help calibrate thresholds.
- UART link between Pico (UART0 at 115200) and Pi (`/dev/serial0`).

## Wiring Summary

### LCD (HD44780, 16‑pin header)
| LCD Pin | Function   | Pico Pin (default) |
|--------:|------------|--------------------|
| 1 (VSS) | GND        | GND                |
| 2 (VDD) | +5V (or 3.3V\*) | 5V (preferably) |
| 3 (V0)  | Contrast   | Middle of 10k pot (ends to VDD/GND) |
| 4 (RS)  | Register   | GP2                |
| 5 (RW)  | Read/Write | GND (write only)   |
| 6 (E)   | Enable     | GP3                |
| 11 (D4) | Data 4     | GP4                |
| 12 (D5) | Data 5     | GP5                |
| 13 (D6) | Data 6     | GP6                |
| 14 (D7) | Data 7     | GP7                |
| 15 (A)  | Backlight+ | +5V via resistor if needed |
| 16 (K)  | Backlight− | GND                |

\* Many 1602 modules work at 5 V logic but read 3.3 V as HIGH—verify your module. Keep RW tied low to avoid the Pico reading 5 V.

### Buttons (HW‑555 / 1602 Keypad‑style)
- All buttons feed a **resistor ladder** into **ADC0 (GP26)** on the Pico.
- See `BUTTON_BANDS` in `main.py` and use the **Select long‑hold** to display raw ADC for easy calibration.

### Pico ↔ Pi 3B (UART)
| Pico | Pi 3B (GPIO header) |
|------|----------------------|
| GP0 (TX) | GPIO15 (RXD0, pin 10) |
| GP1 (RX) | GPIO14 (TXD0, pin 8)  |
| GND      | GND (pin 6/9/14/20/25/30/34/39) |

> Alternatively you can use the Pico’s USB CDC and adjust `terminal_bridge.py` to open `/dev/ttyACM0`. This project ships with the simpler **UART** default.

## Software Architecture

- **Pico (`main.py`)**: 
  - Maintains a local 80×24 character buffer, renders a 16×2 window.
  - Listens for `SCRN` frames from the Pi to refresh the buffer.
  - Sends key commands via `SEND:ENTER`, `SEND:BACKSPACE`, `SEND:TAB`.
  - `UP/DOWN/LEFT/RIGHT` update the viewport only (silent to shell).

- **Pi (`terminal_bridge.py`)**:
  - Spawns your shell in a **PTY** sized to 80×24.
  - Feeds the PTY data into **pyte** (VT100 emulator).
  - Periodically (≈10 Hz) pushes a full screen snapshot to Pico as:
    ```
    SCRN
    <24 lines of exactly 80 chars>
    <EOT 0x04 byte>
    ```
  - Responds to `REQ:SCRN` with an immediate snapshot.
  - Translates `SEND:*` from Pico into PTY keystrokes.

## Installation (Pi 3B)

1. **Copy** this folder to your Pi home directory (eg. `~/pico_1602_terminal_pack/`).
2. Run the installer:
   ```bash
   cd ~/pico_1602_terminal_pack
   ./install.sh
   ```
   - Enables UART, installs Python deps, and sets up a **systemd user service**.
3. **Reboot** if UART config changed, or log out/in to enable user services:
   ```bash
   systemctl --user status pico-terminal.service
   journalctl --user -u pico-terminal.service -f
   ```

### Manual run (without service)
```bash
python3 terminal_bridge.py
# or PICO_SERIAL=/dev/ttyAMA0 python3 terminal_bridge.py
```

## Flashing the Pico (MicroPython)
- Install MicroPython for **RP2040** onto the Pico if you haven’t already.
- Copy `main.py` to the Pico’s filesystem (e.g., via Thonny, mpremote, or rshell).
- Restart the Pico. You should see “Pico 1602 Term — Init…” on the LCD.

## Calibrating the Buttons
1. Long‑hold **Select** to show the current raw ADC reading.
2. Press each button and note the value.
3. Edit `BUTTON_BANDS` in `main.py` with comfortably spaced ranges.
4. Save and reboot the Pico.

## Troubleshooting
- **No serial data:** Confirm `enable_uart=1` and that `/dev/serial0` points to the PL011 UART. Check wiring GP0↔RX, GP1↔TX, GND↔GND.
- **Garbled characters:** Confirm both ends use **115200 baud**.
- **LCD blank:** Recheck contrast (V0), RW to GND, and that RS/E/D4..D7 match code.
- **Backlight too dim/bright:** Use an appropriate resistor or module jumper.

## Safety & Notes
- Avoid reading LCD pins with the Pico when the LCD is 5 V—keep `RW=GND`.
- Share grounds between Pico, LCD, and Pi.
- This is a teaching/reference design; harden it for production uses.
