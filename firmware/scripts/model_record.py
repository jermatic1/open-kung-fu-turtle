"""Commit record for the speech model partition.

The last 4 KB sector of the "model" partition holds {magic, length, crc32} for the model bytes
at the start of the partition. It is written last, so a torn or interrupted install leaves no
valid record and the firmware (turtle_voice.c) refuses to load the model. The CRC is zlib's.

Usage: python3 -I model_record.py srmodels.bin record.bin
"""
import struct, sys, zlib

SECTOR = 4096
PARTITION_SIZE = 0x400000
MAGIC = b'KTSR'
FORMAT = '<4sII'


def max_model_size(partition_size=PARTITION_SIZE):
    return partition_size - SECTOR


def build(model, partition_size=PARTITION_SIZE):
    """The 4096-byte record sector for `model` bytes."""
    if not 0 < len(model) <= max_model_size(partition_size):
        raise ValueError(f'model is {len(model)} bytes, partition holds {max_model_size(partition_size)}')
    head = struct.pack(FORMAT, MAGIC, len(model), zlib.crc32(model) & 0xffffffff)
    return head + b'\xff' * (SECTOR - len(head))


def verify(sector, read, partition_size=PARTITION_SIZE):
    """None if `sector` is a valid record for the bytes read(offset, size) returns; else why not."""
    head = sector[:struct.calcsize(FORMAT)]
    if len(head) < struct.calcsize(FORMAT) or struct.unpack(FORMAT, head)[0] != MAGIC:
        return 'no model installed'
    _, length, crc = struct.unpack(FORMAT, head)
    if not 0 < length <= max_model_size(partition_size):
        return 'model record invalid'
    if zlib.crc32(read(0, length)) & 0xffffffff != crc:
        return 'model CRC mismatch'
    return None


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    with open(sys.argv[1], 'rb') as f:
        record = build(f.read())
    with open(sys.argv[2], 'wb') as f:
        f.write(record)


if __name__ == '__main__':
    main()
