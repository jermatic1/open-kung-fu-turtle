"""Install an app image into the inactive OTA slot of a running MicroPython over USB.

No download mode (the motor driver inputs float there) and no filesystem staging: the image is
streamed as base64 chunks through mpremote's raw REPL and written straight to the partition from
Partition(RUNNING).get_next_update(), then verified with CRC32.

Usage: python3 -I install_via_micropython.py IMAGE [--port /dev/ttyACM0] [--chunk 8192]
       [--set-boot] [--reset]
"""
import argparse, base64, shutil, subprocess, sys, zlib

BLOCK = 4096

# Block-writing helpers shared with install_model.py; they use the global `tgt` partition.
DEVICE_HELPERS = r'''
import binascii
BLK = 4096
def _w(b, blk):
    d = binascii.a2b_base64(b)
    r = len(d) % BLK
    if r:
        d += b'\xff' * (BLK - r)
    m = memoryview(d)
    for i in range(0, len(d), BLK):
        tgt.writeblocks(blk, m[i:i + BLK])
        blk += 1
def _crc(n):
    rb = bytearray(BLK)
    crc = blk = 0
    while n > 0:
        tgt.readblocks(blk, rb)
        crc = binascii.crc32(memoryview(rb)[:min(BLK, n)], crc)
        blk += 1
        n -= BLK
    print('CRC32 %08x' % (crc & 0xffffffff))
'''

# Runs once; globals persist across later `resume exec` calls (no soft reset in between).
DEVICE_SETUP = r'''
from esp32 import Partition
cur = Partition(Partition.RUNNING)
tgt = cur.get_next_update()
''' + DEVICE_HELPERS + r'''
print('INFO', cur.info()[2], tgt.info()[2], tgt.info()[3])
'''

DEVICE_SET_BOOT = "tgt.set_boot(); print('BOOT', tgt.info()[2])"
# Reset directly: the link drops before exec returns, which install() expects. (A deferred
# Timer reset can be held off indefinitely while firmware code is running.)
DEVICE_RESET = "import machine; machine.reset()"
RESET_TIMEOUT = 15


def mpremote_cmd(port):
    exe = shutil.which('mpremote')
    return [exe] if exe else ['uvx', 'mpremote']


def exec_remote(port, code, timeout=None):
    """Run code on the device through the raw REPL without a soft reset; return its output."""
    cmd = [*mpremote_cmd(port), 'connect', port, 'resume', 'exec', code]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if p.returncode != 0:
        sys.exit(f'mpremote failed:\n{p.stdout}{p.stderr}')
    return p.stdout


def field(out, tag, n=1):
    for line in out.splitlines():
        parts = line.split()
        if parts and parts[0] == tag:
            return parts[1:1 + n]
    sys.exit(f'no {tag} in device output:\n{out}')


def chunks(data, size):
    """Yield (first_block, base64 text) for consecutive size-byte slices of data."""
    for off in range(0, len(data), size):
        yield off // BLOCK, base64.b64encode(data[off:off + size]).decode()


def log_flush(msg):
    print(msg, flush=True)


def install(data, remote, chunk=8192, set_boot=False, reset=False, log=log_flush):
    """Stream data to the inactive slot via remote(code) -> output. Returns the verified CRC32."""
    if data[:1] != b'\xe9':
        sys.exit('not an ESP app image (missing 0xE9 magic); pass micropython.bin, not firmware.bin')
    if chunk % BLOCK:
        sys.exit(f'--chunk must be a multiple of {BLOCK}')
    running, target, size = map(int, field(remote(DEVICE_SETUP), 'INFO', 3))
    if running == target:
        sys.exit('target partition is the running one')
    if len(data) > size:
        sys.exit(f'image is {len(data)} bytes, partition holds {size}')
    log(f'writing {len(data)} bytes to partition at {target:#x}')
    done, step = 0, 1
    for blk, text in chunks(data, chunk):
        remote(f'_w({text!r}, {blk})')
        done = min(len(data), (blk * BLOCK) + chunk)
        while done * 10 >= step * len(data) and step <= 10:
            log(f'{step * 10}%')
            step += 1
    want = zlib.crc32(data) & 0xffffffff
    got = field(remote(f'_crc({len(data)})'), 'CRC32')[0]
    if got != f'{want:08x}':
        sys.exit(f'VERIFY FAILED: device {got} != host {want:08x}')
    log(f'verified CRC32 {got}')
    if set_boot:
        log(remote(DEVICE_SET_BOOT).strip())
    if reset:
        try:
            remote(DEVICE_RESET)
        except (SystemExit, subprocess.TimeoutExpired):
            pass  # the link drops as the device resets
        log('reset sent')
    return want


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('image')
    ap.add_argument('--port', default='/dev/ttyACM0')
    ap.add_argument('--chunk', type=int, default=8192, help='raw bytes per exec call (multiple of 4096)')
    ap.add_argument('--set-boot', action='store_true')
    ap.add_argument('--reset', action='store_true')
    a = ap.parse_args()
    with open(a.image, 'rb') as f:
        data = f.read()
    def remote(code):
        return exec_remote(a.port, code, RESET_TIMEOUT if code == DEVICE_RESET else None)

    install(data, remote, a.chunk, a.set_boot, a.reset)


if __name__ == '__main__':
    main()
