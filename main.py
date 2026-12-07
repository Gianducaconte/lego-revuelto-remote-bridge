# LEGO Revuelto bridge
# --------------------
# Lets a LEGO Powered Up remote (88010) drive the LEGO Technic Lamborghini
# Revuelto (42214, Technic Move Hub 88019) with no phone. Runs on an ESP32 with
# MicroPython + aioble. The ESP32 connects to both over Bluetooth and translates
# remote button presses into driving commands.
#
# Hub protocol from Daniele Benedettelli's reverse engineering (MIT licence):
# https://github.com/DanieleBenedettelli/TechnicMoveHub
#
# Controls (default, DRIVE_SIDE = "left"):
#   left  +  / -   forward / reverse (hold)
#   left  red      brake (stops and flashes the brake lights)
#   right +  / -   steer right / left (hold)
#   right red      headlights on / off
#   green          normal / turbo speed (remote light: green = normal, red = turbo)

from micropython import const
from machine import Pin
import time
import asyncio
import bluetooth
import aioble

# ---------------------------------------------------------------- settings ---
REMOTE_NAME = "Handset"       # default name of the 88010 remote
HUB_NAME = "Technic Move"     # default name of the car's hub
DRIVE_SIDE = "left"           # side of the remote that drives; the other side steers
SPEED_NORMAL = 60             # % top speed in normal mode
SPEED_TURBO = 100             # % top speed in turbo mode
STEER_MAX = 100               # % steering lock (hub clamps around 97)
ACCEL_STEP = 10               # % speed added every 50 ms when speeding up (100 = instant)
DECEL_STEP = 25               # % speed removed every 50 ms when slowing down
INVERT_DRIVE = False          # flip if + drives backwards
INVERT_STEER = False          # flip if + steers left
STATUS_LED_PIN = 2            # blue on-board LED of most ESP32 DevKit boards
DEBUG = True                  # print what happens on the USB serial console

# ---------------------------------------------------------------- protocol ---
LWP_SERVICE = bluetooth.UUID("00001623-1212-efde-1623-785feabcd123")
LWP_CHAR = bluetooth.UUID("00001624-1212-efde-1623-785feabcd123")

# Remote: buttons on ports 0 (left) and 1 (right), light on port 0x34.
_PORT_LEFT = const(0x00)
_PORT_RIGHT = const(0x01)
_PORT_REMOTE_LED = const(0x34)

# Button values reported by the remote.
NONE, PLUS, MINUS, RED = 0, 1, -1, 2
_BUTTON_VALUES = {0x00: NONE, 0x01: PLUS, 0xFF: MINUS, 0x7F: RED}

# LEGO colour numbers for the remote light.
C_OFF, C_BLUE, C_GREEN, C_YELLOW, C_ORANGE, C_RED = 0, 3, 6, 7, 8, 9

# Car lights byte for the drive command.
LIGHTS_ON = 0b000
LIGHTS_OFF = 0b100
BRAKE_LIGHT = 0b001


def log(*args):
    if DEBUG:
        print(*args)


# ------------------------------------------------------------------- state ---
class State:
    remote_conn = None
    remote_char = None
    hub_conn = None
    hub_char = None
    left = NONE
    right = NONE
    turbo = False


s = State()


def remote_ok():
    return s.remote_conn is not None and s.remote_conn.is_connected() and s.remote_char is not None


def hub_ok():
    return s.hub_conn is not None and s.hub_conn.is_connected() and s.hub_char is not None


async def write(char, data, response=False):
    try:
        await char.write(bytes(data), response)
        return True
    except Exception as e:
        log("write failed:", e)
        return False


async def set_remote_light(color):
    if remote_ok():
        await write(s.remote_char, [0x08, 0x00, 0x81, _PORT_REMOTE_LED, 0x11, 0x51, 0x00, color])


async def show_mode_on_remote():
    if not hub_ok():
        await set_remote_light(C_ORANGE)   # remote ready, still looking for the car
    else:
        await set_remote_light(C_RED if s.turbo else C_GREEN)


def drive_cmd(speed, steer, lights):
    return [0x0D, 0x00, 0x81, 0x36, 0x11, 0x51, 0x00, 0x03, 0x00,
            speed & 0xFF, steer & 0xFF, lights & 0xFF, 0x00]


# -------------------------------------------------------------- scanning ---
async def find_device(want_remote, want_hub):
    async with aioble.scan(5000, interval_us=30000, window_us=30000, active=True) as scanner:
        async for result in scanner:
            name = result.name()
            if not name:
                continue
            if want_remote and REMOTE_NAME in name:
                log("found remote:", name)
                return "remote", result.device
            if want_hub and HUB_NAME in name:
                log("found car:", name)
                return "hub", result.device
    return None, None


# ----------------------------------------------------------------- remote ---
async def connect_remote(device):
    conn = await device.connect(timeout_ms=5000)
    try:
        svc = await conn.service(LWP_SERVICE)
        char = await svc.characteristic(LWP_CHAR)
        await char.subscribe(notify=True)
        asyncio.create_task(remote_listener(conn, char))
        # The remote ignores setup sent straight after connecting: give it a moment.
        await asyncio.sleep_ms(1000)
        # Ask for button updates on both sides (mode 1, delta 1, notify on).
        for port in (_PORT_LEFT, _PORT_RIGHT):
            await write(char, [0x0A, 0x00, 0x41, port, 0x01, 0x01, 0x00, 0x00, 0x00, 0x01], True)
            await asyncio.sleep_ms(100)
    except Exception as e:
        log("remote setup failed:", type(e).__name__, e)
        await conn.disconnect()
        return
    s.remote_conn, s.remote_char = conn, char
    s.left = s.right = NONE
    log("remote connected")
    await show_mode_on_remote()


async def remote_listener(conn, char):
    try:
        while conn.is_connected():
            data = await char.notified()
            handle_remote(data)
    except Exception as e:
        log("remote listener stopped:", type(e).__name__, e)
    if s.remote_conn is conn:
        s.remote_conn = s.remote_char = None
        s.left = s.right = NONE     # failsafe: lost remote = stop the car
        log("remote disconnected")


def handle_remote(data):
    if len(data) < 5:
        return
    msg_type = data[2]
    if msg_type == 0x45:                       # port value
        port, value = data[3], data[4]
        button = _BUTTON_VALUES.get(value, NONE)
        log("button", "left" if port == _PORT_LEFT else "right" if port == _PORT_RIGHT else port, button)
        if port == _PORT_LEFT:
            s.left = button
        elif port == _PORT_RIGHT:
            s.right = button
    elif msg_type == 0x08 and data[3] == 0x02:  # green button (HW network message)
        if data[4] == 0x01:                    # pressed
            s.turbo = not s.turbo
            log("turbo" if s.turbo else "normal speed")
            asyncio.create_task(show_mode_on_remote())


# -------------------------------------------------------------------- car ---
async def connect_hub(device):
    conn = await device.connect(timeout_ms=5000)
    try:
        # The car only accepts driving commands over an encrypted link.
        await conn.pair(bond=True, le_secure=True)
        svc = await conn.service(LWP_SERVICE)
        char = await svc.characteristic(LWP_CHAR)
        # Steering calibration.
        await write(char, bytes.fromhex("0d008136115100030000001000"))
        await asyncio.sleep_ms(100)
        await write(char, bytes.fromhex("0d008136115100030000000800"))
        await asyncio.sleep_ms(100)
    except Exception as e:
        log("car setup failed:", type(e).__name__, e)
        await conn.disconnect()
        return
    s.hub_conn, s.hub_char = conn, char
    log("car connected")
    await show_mode_on_remote()
    asyncio.create_task(hub_watch(conn))


async def hub_watch(conn):
    try:
        await conn.disconnected(timeout_ms=None)
    except Exception:
        pass
    if s.hub_conn is conn:
        s.hub_conn = s.hub_char = None
        log("car disconnected")
        await show_mode_on_remote()


# ------------------------------------------------------------------ drive ---
async def drive_loop():
    speed = 0
    lights = LIGHTS_ON
    prev_light_btn = False
    last_cmd = None
    last_sent = 0
    brake_until = 0
    while True:
        await asyncio.sleep_ms(50)
        drive_btn, steer_btn = (s.left, s.right) if DRIVE_SIDE == "left" else (s.right, s.left)
        if not remote_ok():
            drive_btn = steer_btn = NONE

        top = SPEED_TURBO if s.turbo else SPEED_NORMAL
        target = top if drive_btn == PLUS else -top if drive_btn == MINUS else 0
        if INVERT_DRIVE:
            target = -target

        now = time.ticks_ms()
        if drive_btn == RED:
            if speed != 0:
                brake_until = time.ticks_add(now, 400)
            speed = 0
        elif abs(target) > abs(speed) and (speed == 0 or (target > 0) == (speed > 0)):
            speed += max(-ACCEL_STEP, min(ACCEL_STEP, target - speed))
        else:
            speed += max(-DECEL_STEP, min(DECEL_STEP, target - speed))

        steer = STEER_MAX if steer_btn == PLUS else -STEER_MAX if steer_btn == MINUS else 0
        if INVERT_STEER:
            steer = -steer

        light_btn = steer_btn == RED
        if light_btn and not prev_light_btn:
            lights = LIGHTS_OFF if lights == LIGHTS_ON else LIGHTS_ON
        prev_light_btn = light_btn

        braking = drive_btn == RED or time.ticks_diff(brake_until, now) > 0
        cmd = (speed, steer, lights | (BRAKE_LIGHT if braking else 0))

        if not hub_ok():
            last_cmd = None
            continue
        # Send on change, and refresh once a second.
        if cmd != last_cmd or time.ticks_diff(now, last_sent) > 1000:
            if cmd != last_cmd:
                log("drive speed=%d steer=%d lights=%d" % cmd)
            if await write(s.hub_char, drive_cmd(*cmd)):
                last_cmd, last_sent = cmd, now


# ------------------------------------------------------------- status LED ---
async def status_led():
    # slow blink: looking for both, fast blink: one connected, solid: ready.
    led = Pin(STATUS_LED_PIN, Pin.OUT)
    while True:
        r, h = remote_ok(), hub_ok()
        if r and h:
            led.value(1)
            await asyncio.sleep_ms(200)
            continue
        period = 150 if (r or h) else 600
        led.value(1)
        await asyncio.sleep_ms(period)
        led.value(0)
        await asyncio.sleep_ms(period)


async def remote_keepalive():
    # Re-send the remote's light colour now and then so the link never sits idle.
    while True:
        await asyncio.sleep_ms(5000)
        if remote_ok():
            await show_mode_on_remote()


# ------------------------------------------------------------------- main ---
async def main():
    log("LEGO Revuelto bridge: turn on the remote (green button) and the car.")
    asyncio.create_task(status_led())
    asyncio.create_task(drive_loop())
    asyncio.create_task(remote_keepalive())
    while True:
        want_remote, want_hub = not remote_ok(), not hub_ok()
        if not (want_remote or want_hub):
            await asyncio.sleep_ms(500)
            continue
        try:
            kind, device = await find_device(want_remote, want_hub)
            if kind == "remote":
                await connect_remote(device)
            elif kind == "hub":
                await connect_hub(device)
        except Exception as e:
            log("connect error:", type(e).__name__, e)
            await asyncio.sleep_ms(500)


asyncio.run(main())
