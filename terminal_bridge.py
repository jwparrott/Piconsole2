#!/usr/bin/env python3
"""
terminal_bridge.py — Raspberry Pi 3B side
- Spawns a shell in a PTY (80x24) and maintains a VT100 screen buffer using pyte.
- Talks to Pico via UART (/dev/serial0 by default) at 115200 bps.
- Protocol:
   * From Pico:
        "REQ:SCRN\n"        -> Force full-screen snapshot to Pico
        "SEND:ENTER\n"      -> Send Enter to PTY
        "SEND:BACKSPACE\n"  -> Send Backspace (DEL) to PTY
        "SEND:TAB\n"        -> Send Tab to PTY
   * To Pico:
        "SCRN\n" + 24 lines of 80 chars + EOT 0x04
"""
import os, sys, time, pty, fcntl, termios, struct, select, signal, subprocess
import pyte
import serial

SERIAL_DEV = os.environ.get("PICO_SERIAL", "/dev/serial0")
BAUD = 115200
TERM_COLS = 80
TERM_ROWS = 24

def set_winsize(fd, rows, cols, xpixel=0, ypixel=0):
    # TIOCSWINSZ
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, xpixel, ypixel))

def spawn_shell():
    master, slave = pty.openpty()
    set_winsize(master, TERM_ROWS, TERM_COLS)
    # Use bash as login shell, fall back to sh
    shell = os.environ.get("SHELL", "/bin/bash")
    proc = subprocess.Popen([shell], preexec_fn=os.setsid, stdin=slave, stdout=slave, stderr=slave, close_fds=True)
    os.close(slave)
    return master, proc

def make_screen():
    screen = pyte.Screen(TERM_COLS, TERM_ROWS)
    stream = pyte.Stream(screen)
    return screen, stream

def snapshot(screen):
    # Return list of lines, each exactly 80 chars (pad with spaces)
    lines = []
    for r in range(screen.lines):
        row = screen.display[r]
        if len(row) < TERM_COLS:
            row = row + " " * (TERM_COLS - len(row))
        else:
            row = row[:TERM_COLS]
        lines.append(row)
    return lines

def send_snapshot(ser, screen):
    lines = snapshot(screen)
    ser.write(b"SCRN\n")
    for ln in lines:
        ser.write((ln + "\n").encode("utf-8", "ignore"))
    ser.write(b"\x04")  # EOT

def main():
    # Open serial to Pico
    ser = serial.Serial(SERIAL_DEV, BAUD, timeout=0)
    master_fd, proc = spawn_shell()
    screen, stream = make_screen()

    last_send = 0
    dirty = True  # force initial send

    try:
        while True:
            # Read from PTY and feed to pyte
            rlist, _, _ = select.select([master_fd, ser.fileno()], [], [], 0.03)

            if master_fd in rlist:
                try:
                    data = os.read(master_fd, 4096)
                except OSError:
                    data = b""
                if data:
                    # decode ANSI through pyte
                    try:
                        stream.feed(data.decode("utf-8", "ignore"))
                    except Exception:
                        pass
                    dirty = True

            if ser.fileno() in rlist:
                try:
                    sdata = ser.read(1024)
                except Exception:
                    sdata = b""
                if sdata:
                    for line in sdata.splitlines():
                        if line == b"REQ:SCRN":
                            send_snapshot(ser, screen)
                        elif line.startswith(b"SEND:"):
                            cmd = line[5:].decode("utf-8", "ignore").strip().upper()
                            if cmd == "ENTER":
                                os.write(master_fd, b"\r")
                            elif cmd == "BACKSPACE":
                                os.write(master_fd, b"\x7f")
                            elif cmd == "TAB":
                                os.write(master_fd, b"\t")

            # Periodically push screen if dirty (throttle to ~10 Hz)
            now = time.time()
            if dirty and (now - last_send) > 0.1:
                send_snapshot(ser, screen)
                last_send = now
                dirty = False

            # Check shell process
            if proc.poll() is not None:
                # respawn a shell after exit
                master_fd, proc = spawn_shell()
                screen, stream = make_screen()
                dirty = True

    except KeyboardInterrupt:
        pass
    finally:
        try:
            ser.close()
        except Exception:
            pass
        try:
            os.close(master_fd)
        except Exception:
            pass

if __name__ == "__main__":
    main()
