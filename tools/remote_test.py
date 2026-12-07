# Diagnostic: connect only to the 88010 remote and print every message it sends.
# Run with:  mpremote connect /dev/cu.usbserial-XXXX run tools/remote_test.py
# Turn the remote on (green button) first, then press buttons for 40 seconds.
import bluetooth, asyncio, time
bluetooth.BLE().active(False)   # drop any connections left by main.py
import aioble

SVC = bluetooth.UUID("00001623-1212-efde-1623-785feabcd123")
CH = bluetooth.UUID("00001624-1212-efde-1623-785feabcd123")


def hx(b):
    return " ".join("%02x" % x for x in b)


async def main():
    dev = None
    async with aioble.scan(15000, interval_us=30000, window_us=30000, active=True) as sc:
        async for r in sc:
            if r.name() and "Handset" in r.name():
                dev = r.device
                break
    if not dev:
        print("NO REMOTE FOUND")
        return
    conn = await dev.connect(timeout_ms=5000)
    print("connected")
    svc = await conn.service(SVC)
    ch = await svc.characteristic(CH)
    print("props", ch.properties)
    await ch.subscribe(notify=True)
    print("subscribed")

    async def reader():
        while True:
            d = await ch.notified()
            print(time.ticks_ms(), "RX", hx(d))

    asyncio.create_task(reader())
    await asyncio.sleep_ms(1500)
    for port in (0, 1):
        await ch.write(bytes([0x0A, 0x00, 0x41, port, 0x01, 1, 0, 0, 0, 1]), True)
        print("button updates enabled on port", port)
        await asyncio.sleep_ms(200)
    await ch.write(bytes([0x08, 0x00, 0x81, 0x34, 0x11, 0x51, 0x00, 6]), True)
    print("light set to green; PRESS BUTTONS NOW")
    await asyncio.sleep(40)
    await conn.disconnect()
    print("done")


asyncio.run(main())
