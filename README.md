# LEGO Revuelto Remote Bridge

![Powered Up remote 88010 → ESP32 bridge → LEGO Technic Lamborghini Revuelto 42214](docs/cover.png)

Drive the **LEGO Technic Lamborghini Revuelto (42214)** with the **LEGO Powered Up train
remote (88010)**, with no phone and no app. A cheap ESP32 board sits in between: it connects
to the remote and to the car over Bluetooth at the same time and turns button presses into
driving commands.

Tested on real hardware: driving, steering, brake, lights and turbo all work.

```
 88010 remote  ──BLE──▶  ESP32 (MicroPython)  ──BLE, encrypted──▶  Technic Move Hub (42214)
  buttons                 translates buttons                        drive + steer + lights
```

## Why a bridge is needed

- The car uses the **Technic Move Hub (88019)**, the same hub as in 42176 Porsche GT4 and
  42239 Batmobile Tumbler. It only works with the LEGO Control+ app.
- Its firmware is **password-locked**, so Pybricks or other custom firmware can't be
  installed ([Pybricks docs](https://docs.pybricks.com/en/latest/pupdevices/technicmovehub.html)).
- The **88010 remote can't be reprogrammed** either, and it doesn't pair with this hub.
- So a third device has to talk to both. An ESP32 can hold both Bluetooth connections, pair
  securely with the hub, and run standalone from a power bank.

## What you need

- Any classic **ESP32 dev board** (tested on an old ESP-WROOM-32 DevKit with micro-USB)
- LEGO Powered Up remote **88010**
- LEGO Technic **42214** (should also work with 42176 / 42239, which use the same hub; untested)
- A USB charger or power bank for the ESP32

## Controls

| Remote button | Action |
|---|---|
| Left + / − (hold) | Forward / reverse, with smooth acceleration |
| Left red | Brake (brake lights flash) |
| Right + / − (hold) | Steer right / left |
| Right red | Headlights on / off |
| Green | Normal speed (60%) / turbo (100%) |

**Remote light:** orange = remote connected, looking for the car · green = ready, normal
speed · red = ready, turbo.

**ESP32 blue LED:** slow blink = looking for both · fast blink = one connected · solid = ready.

## Playing

1. Power the ESP32.
2. Turn on the car (hub button) and the remote (green button), in either order.
3. When the remote light turns green, drive.
4. Close the LEGO Control+ app on any phone first. The hub accepts one connection at a time.
5. If the remote or the car drops, the car stops and the ESP32 reconnects automatically.
   Press the remote's green button to wake it again.

## Installing

Run these once, from this folder, with the board connected over USB. Replace the port with
yours (`ls /dev/cu.*` on macOS, `/dev/ttyUSB0` on Linux, `COM3` on Windows).

```bash
pip3 install esptool mpremote
```

Download the MicroPython firmware for **ESP32_GENERIC** from
[micropython.org](https://micropython.org/download/ESP32_GENERIC/). Tested with v1.26.1.

```bash
esptool --port /dev/cu.usbserial-0001 erase-flash
```

```bash
esptool --port /dev/cu.usbserial-0001 --baud 460800 write-flash 0x1000 ESP32_GENERIC-20250911-v1.26.1.bin
```

```bash
mpremote connect /dev/cu.usbserial-0001 mip install aioble
```

```bash
mpremote connect /dev/cu.usbserial-0001 cp main.py :main.py + reset
```

The program starts by itself every time the board is powered.

## Settings

The top of [`main.py`](main.py) holds the settings:

| Setting | Default | Meaning |
|---|---|---|
| `DRIVE_SIDE` | `"left"` | Side of the remote that drives; the other side steers |
| `SPEED_NORMAL` / `SPEED_TURBO` | `60` / `100` | Top speed in % for each mode |
| `ACCEL_STEP` / `DECEL_STEP` | `10` / `25` | Speed change in % every 50 ms (100 = instant) |
| `STEER_MAX` | `100` | Steering lock in % |
| `INVERT_DRIVE` / `INVERT_STEER` | `False` | Flip if a direction comes out backwards |
| `REMOTE_NAME` / `HUB_NAME` | `"Handset"` / `"Technic Move"` | Bluetooth names to look for |
| `DEBUG` | `True` | Print events on the USB serial console |

After changing a setting, upload `main.py` again with the last install command.

## Troubleshooting

- **See what the board is doing:** `mpremote connect <port> repl`, then press the board's EN/RST
  button. It logs connections, button presses and every drive command.
- **Remote connects but buttons do nothing:** run the diagnostic, which prints every raw
  message from the remote:
  `mpremote connect <port> run tools/remote_test.py`
- **`mpremote mip install` fails with an SSL certificate error on macOS** (python.org Python):
  prefix the command with
  `SSL_CERT_FILE=$(python3 -c "import certifi;print(certifi.where())")`.
- **Reading the serial port from your own script resets the board:** on most dev boards DTR/RTS
  are wired to reset. Set both to `False` before opening the port.

## Protocol notes

Both devices speak the [LEGO Wireless Protocol 3](https://lego.github.io/lego-ble-wireless-protocol-docs/)
on service `00001623-1212-efde-1623-785feabcd123`, characteristic
`00001624-1212-efde-1623-785feabcd123`.

**Technic Move Hub (car)**, from [Daniele Benedettelli's reverse engineering](https://github.com/DanieleBenedettelli/TechnicMoveHub):

- The hub must be **paired** (bonded, encrypted, no MITM) before it accepts drive commands.
- Steering calibration: `0d008136115100030000001000`, then `0d008136115100030000000800`.
- Drive: `0d 00 81 36 11 51 00 03 00 <speed> <steer> <lights> 00`, with speed and steer as
  signed bytes from −100 to 100.
- Lights byte: `0x00` on · `0x04` off · bit `0x01` = brake lights.

**88010 remote**, as observed on the hardware:

- Wait about 1 s after connecting before sending setup. The remote ignores setup sent straight
  away. Write with response.
- Enable button updates per side: `0a 00 41 <port> 01 01 00 00 00 01`, with port `00` = left
  and `01` = right.
- Button messages: `05 00 45 <port> <value>`, where `01` = +, `ff` = −, `7f` = red,
  `00` = released.
- Green button: `05 00 08 02 01` when pressed, `04 00 08 03` when released.
- Remote light colour: `08 00 81 34 11 51 00 <colour>` (LEGO colour numbers, e.g. 6 = green,
  9 = red).

## Credits

- Hub protocol: [DanieleBenedettelli/TechnicMoveHub](https://github.com/DanieleBenedettelli/TechnicMoveHub) (MIT)
- Bluetooth library: [aioble](https://github.com/micropython/micropython-lib/tree/master/micropython/bluetooth/aioble) from micropython-lib
- Alternative with a gamepad and a browser: [msmiyels/move-hub-pad](https://github.com/msmiyels/move-hub-pad)

## Disclaimer

LEGO, Technic, Powered Up and Control+ are trademarks of the LEGO Group, which does not
sponsor, authorise or endorse this project. Lamborghini and Revuelto are trademarks of
Automobili Lamborghini S.p.A. Use at your own risk.

## License

[MIT](LICENSE)
