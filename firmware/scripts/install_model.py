"""Install the speech model (srmodels.bin) into the "model" partition of a running MicroPython over USB.

Same transport as install_via_micropython.py (no download mode). Order on the device: stop voice
(unmaps the model), erase the commit record, stream the model, verify its CRC32, write the
record last, then optionally reset. An interrupted install leaves no valid record, so the
firmware keeps voice off instead of loading a half-written model.

Usage: python3 -I install_model.py srmodels.bin [--port /dev/ttyACM0] [--chunk 8192] [--reset]
"""
import argparse, base64, os, subprocess, sys, zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import install_via_micropython as base
import model_record

BLOCK = base.BLOCK

DEVICE_SETUP = r'''
from esp32 import Partition
try:
    import turtle_voice
    turtle_voice.deinit()
except ImportError:
    pass
tgt = Partition.find(Partition.TYPE_DATA, label='model')[0]
''' + base.DEVICE_HELPERS + r'''
_last = tgt.info()[3] // BLK - 1
def _rec(b):
    tgt.writeblocks(_last, binascii.a2b_base64(b))
tgt.writeblocks(_last, b'\xff' * BLK)
print('INFO', tgt.info()[2], tgt.info()[3])
'''


def install(data, remote, chunk=8192, reset=False, log=base.log_flush):
    """Stream data to the model partition via remote(code) -> output. Returns the verified CRC32."""
    if chunk % BLOCK:
        sys.exit(f'--chunk must be a multiple of {BLOCK}')
    _, size = map(int, base.field(remote(DEVICE_SETUP), 'INFO', 2))
    try:
        record = model_record.build(data, size)
    except ValueError as e:
        sys.exit(str(e))
    log(f'writing {len(data)} bytes to the model partition ({size} bytes)')
    step = 1
    for blk, text in base.chunks(data, chunk):
        remote(f'_w({text!r}, {blk})')
        done = min(len(data), blk * BLOCK + chunk)
        while done * 10 >= step * len(data) and step <= 10:
            log(f'{step * 10}%')
            step += 1
    want = zlib.crc32(data) & 0xffffffff
    got = base.field(remote(f'_crc({len(data)})'), 'CRC32')[0]
    if got != f'{want:08x}':
        sys.exit(f'VERIFY FAILED: device {got} != host {want:08x}')
    log(f'verified CRC32 {got}')
    remote(f'_rec({base64.b64encode(record).decode()!r})')
    log('commit record written')
    if reset:
        try:
            remote(base.DEVICE_RESET)
        except (SystemExit, subprocess.TimeoutExpired):
            pass  # the link drops as the device resets
        log('reset sent')
    return want


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('model')
    ap.add_argument('--port', default='/dev/ttyACM0')
    ap.add_argument('--chunk', type=int, default=8192, help='raw bytes per exec call (multiple of 4096)')
    ap.add_argument('--reset', action='store_true')
    a = ap.parse_args()
    with open(a.model, 'rb') as f:
        data = f.read()

    def remote(code):
        return base.exec_remote(a.port, code, base.RESET_TIMEOUT if code == base.DEVICE_RESET else None)

    install(data, remote, a.chunk, a.reset)


if __name__ == '__main__':
    main()
