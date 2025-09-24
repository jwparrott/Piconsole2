# main.py — MicroPython on Raspberry Pi Pico
# 16x2 HD44780 LCD (parallel, 4‑bit) + analog button ladder on ADC0
# Communicates with Raspberry Pi 3B over UART0 @115200 (GP0=TX, GP1=RX)
#
# Viewport scrolling (UP/DOWN/LEFT/RIGHT) navigates across an 80x24 screen
# buffer that mirrors the Pi shell. Select=Enter. Hold LEFT=Backspace.
# Hold RIGHT=Tab. Long‑hold SELECT for ~1.5s to show raw ADC for calibration.
#
# Wiring (default pins; change in CONFIG):
#  LCD RS -> GP2, E -> GP3, D4..D7 -> GP4..GP7, RW -> GND
#  LCD VSS -> GND, VDD -> 5V (or 3.3V if module allows), V0 -> contrast pot
#  LCD A/K -> backlight 5V/GND (or via current‑limit resistor)
#  Buttons: resistor ladder -> ADC0 (GP26)
#  UART: Pico GP0 (TX) -> Pi RX (GPIO15, pin 10); Pico GP1 (RX) <- Pi TX (GPIO14, pin 8); GNDs common
#
# Notes:
#  - Screen size assumed 80x24. The Pi bridge will send full snapshots.
#  - To force a refresh request, short‑press RIGHT+LEFT together (within 250 ms).

from machine import Pin, ADC, UART
import utime

# ---------------- CONFIG ----------------
LCD_RS = Pin(2, Pin.OUT)
LCD_E  = Pin(3, Pin.OUT)
LCD_D4 = Pin(4, Pin.OUT)
LCD_D5 = Pin(5, Pin.OUT)
LCD_D6 = Pin(6, Pin.OUT)
LCD_D7 = Pin(7, Pin.OUT)

ADC_PIN = ADC(26)  # GP26 / ADC0

UART_PORT = 0
UART_TX_PIN = 0   # GP0
UART_RX_PIN = 1   # GP1
BAUD = 115200

LCD_COLS = 16
LCD_ROWS = 2

TERM_COLS = 80
TERM_ROWS = 24

# Button thresholds (raw ADC 0..65535). Adjust to your ladder.
# These nominal bands roughly match common "1602 keypad shield" ratios.
BUTTON_BANDS = {
    "RIGHT": (0, 3000),
    "UP":    (3001, 7000),
    "DOWN":  (7001, 14000),
    "LEFT":  (14001, 22000),
    "SELECT":(22001, 35000),
}
# Debounce / long‑press timings (ms)
DEBOUNCE_MS = 60
LONG_MS = 800
CHORD_MS = 250  # allowed window to chord LEFT+RIGHT

# ------------- HD44780 DRIVER (4‑bit) -------------
def lcd_pulse_enable():
    LCD_E.value(0)
    utime.sleep_us(1)
    LCD_E.value(1)
    utime.sleep_us(1)
    LCD_E.value(0)
    utime.sleep_us(100)

def lcd_write4(bits, rs):
    LCD_RS.value(1 if rs else 0)
    LCD_D4.value((bits >> 0) & 1)
    LCD_D5.value((bits >> 1) & 1)
    LCD_D6.value((bits >> 2) & 1)
    LCD_D7.value((bits >> 3) & 1)
    lcd_pulse_enable()

def lcd_write8(bits, rs):
    lcd_write4((bits >> 4) & 0x0F, rs)
    lcd_write4(bits & 0x0F, rs)

def lcd_cmd(cmd):
    lcd_write8(cmd, rs=0)

def lcd_char(ch):
    lcd_write8(ch, rs=1)

def lcd_init():
    # 4‑bit init sequence
    utime.sleep_ms(50)
    LCD_RS.value(0); LCD_E.value(0)
    # Function set (force 4‑bit)
    lcd_write4(0x03, 0); utime.sleep_ms(5)
    lcd_write4(0x03, 0); utime.sleep_us(150)
    lcd_write4(0x03, 0); utime.sleep_us(150)
    lcd_write4(0x02, 0)  # 4‑bit
    # Function set: 4‑bit, 2 lines, 5x8 dots
    lcd_cmd(0x28)
    # Display ON, Cursor OFF, Blink OFF
    lcd_cmd(0x0C)
    # Clear
    lcd_cmd(0x01); utime.sleep_ms(2)
    # Entry mode: increment, no shift
    lcd_cmd(0x06)

def lcd_clear():
    lcd_cmd(0x01); utime.sleep_ms(2)

def lcd_set_cursor(col, row):
    row_offsets = [0x00, 0x40]
    lcd_cmd(0x80 | (col + row_offsets[row]))

def lcd_print(s):
    for c in s:
        lcd_char(ord(c))

# ------------- BUTTON HANDLING -------------
class ButtonReader:
    def __init__(self, adc):
        self.adc = adc
        self.last = None
        self.last_time = utime.ticks_ms()
        self.down_time = None

    def read_raw(self):
        return self.adc.read_u16()

    def which(self, raw):
        for name, (lo, hi) in BUTTON_BANDS.items():
            if lo <= raw <= hi:
                return name
        return None

    def read_event(self):
        """Return (event_type, name, duration_ms or None)
           event_type in {"down","up","hold","none"}
        """
        now = utime.ticks_ms()
        raw = self.read_raw()
        name = self.which(raw)

        if name != self.last:
            # debounce edge
            if utime.ticks_diff(now, self.last_time) < DEBOUNCE_MS:
                return ("none", None, None)
            self.last_time = now
            if name is not None:
                self.down_time = now
                self.last = name
                return ("down", name, None)
            else:
                # released
                if self.last is not None and self.down_time is not None:
                    dur = utime.ticks_diff(now, self.down_time)
                else:
                    dur = None
                released = self.last
                self.last = None
                self.down_time = None
                return ("up", released, dur)
        else:
            # same state; check hold
            if name is not None and self.down_time is not None:
                dur = utime.ticks_diff(now, self.down_time)
                if dur >= LONG_MS:
                    # one‑shot hold event
                    self.down_time = None  # avoid repeating
                    return ("hold", name, dur)
        return ("none", None, None)

# ------------- TERMINAL VIEWPORT + UART -------------
uart = UART(UART_PORT, BAUD, tx=UART_TX_PIN, rx=UART_RX_PIN, bits=8, parity=None, stop=1)
buttons = ButtonReader(ADC_PIN)

# Screen buffer 80x24 of spaces
screen = [[" "] * TERM_COLS for _ in range(TERM_ROWS)]
view_col = 0
view_row = 0

def clamp(v, lo, hi):
    return lo if v < lo else (hi if v > hi else v)

def redraw():
    lcd_set_cursor(0,0)
    line0 = "".join(screen[view_row][view_col:view_col+LCD_COLS])
    lcd_print(line0.ljust(LCD_COLS)[:LCD_COLS])
    lcd_set_cursor(0,1)
    line1 = "".join(screen[view_row+1 if view_row+1<TERM_ROWS else view_row][view_col:view_col+LCD_COLS])
    lcd_print(line1.ljust(LCD_COLS)[:LCD_COLS])

def request_screen():
    uart.write(b"REQ:SCRN\n")

def send_key(cmd):
    msg = "SEND:{}\n".format(cmd)
    uart.write(msg.encode())

def process_incoming():
    # Expect protocol blocks starting with "SCRN\n" followed by 24 lines, then "\x04"
    if not uart.any():
        return
    data = uart.read()
    if not data:
        return
    # Simple stateful parser: accumulate in buffer
    process_incoming.buf += data
    while True:
        # Look for header
        if not process_incoming.in_frame:
            idx = process_incoming.buf.find(b"SCRN\n")
            if idx == -1:
                # keep buffer from growing too large
                if len(process_incoming.buf) > 4096:
                    process_incoming.buf = process_incoming.buf[-4096:]
                return
            # discard prior
            process_incoming.buf = process_incoming.buf[idx+5:]
            process_incoming.in_frame = True
        # In frame: wait for EOT 0x04
        eot = process_incoming.buf.find(b"\x04")
        if eot == -1:
            return
        payload = process_incoming.buf[:eot]
        process_incoming.buf = process_incoming.buf[eot+1:]
        process_incoming.in_frame = False
        # Parse lines
        lines = payload.split(b"\n")
        # accept >= TERM_ROWS lines (extra ignored), pad if fewer
        rows = []
        for i in range(TERM_ROWS):
            if i < len(lines):
                # decode, pad/crop to TERM_COLS
                try:
                    s = lines[i].decode("utf-8", "ignore")
                except:
                    s = ""
                s = s.replace("\r","")
                if len(s) < TERM_COLS:
                    s = s + " " * (TERM_COLS - len(s))
                else:
                    s = s[:TERM_COLS]
            else:
                s = " " * TERM_COLS
            rows.append(list(s))
        # update buffer
        for r in range(TERM_ROWS):
            screen[r] = rows[r]
        redraw()

# init static attributes
process_incoming.buf = b""
process_incoming.in_frame = False

def show_startup():
    lcd_clear()
    lcd_set_cursor(0,0); lcd_print("Pico 1602 Term")
    lcd_set_cursor(0,1); lcd_print("Init...")

def show_adc_value(raw):
    lcd_clear()
    lcd_set_cursor(0,0); lcd_print("Calibrate A0")
    lcd_set_cursor(0,1); lcd_print("{:5d}".format(raw))

def main():
    lcd_init()
    show_startup()
    request_screen()
    last_lr_window = []
    while True:
        process_incoming()
        ev, name, dur = buttons.read_event()

        # Chord RIGHT+LEFT within CHORD_MS to force refresh
        now = utime.ticks_ms()
        # Record down edges with time
        if ev == "down" and name in ("LEFT","RIGHT"):
            last_lr_window.append((name, now))
            # clean window
            last_lr_window = [(n,t) for (n,t) in last_lr_window if utime.ticks_diff(now,t) <= CHORD_MS]
            if len(last_lr_window) >= 2:
                # both present?
                have = {n for (n,_) in last_lr_window}
                if "LEFT" in have and "RIGHT" in have:
                    request_screen()
                    last_lr_window.clear()

        if ev == "hold":
            if name == "LEFT":
                send_key("BACKSPACE")
            elif name == "RIGHT":
                send_key("TAB")
            elif name == "SELECT":
                raw = buttons.read_raw()
                show_adc_value(raw)
                utime.sleep_ms(800)
                redraw()
        elif ev == "up":
            # short release events
            if name == "UP":
                global view_row
                view_row = clamp(view_row-1, 0, TERM_ROWS-1)
                redraw()
            elif name == "DOWN":
                view_row = clamp(view_row+1, 0, TERM_ROWS-2)
                redraw()
            elif name == "LEFT":
                global view_col
                view_col = clamp(view_col-1, 0, TERM_COLS-LCD_COLS)
                redraw()
            elif name == "RIGHT":
                view_col = clamp(view_col+1, 0, TERM_COLS-LCD_COLS)
                redraw()
            elif name == "SELECT":
                send_key("ENTER")

        utime.sleep_ms(10)

if __name__ == "__main__":
    main()
