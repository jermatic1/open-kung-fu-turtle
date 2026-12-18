"""Generate an otadata image (0x2000 bytes) selecting OTA slot 1 or 2.

Each 32-byte esp_ota_select_entry_t: ota_seq u32, seq_label[20], ota_state u32,
crc u32 (esp_rom_crc32_le(UINT32_MAX, &ota_seq, 4)). Slot = (seq - 1) % 2.
Usage: gen_otadata.py <1|2> <out.bin>
"""
import struct
import sys
import zlib

ESP_OTA_IMG_VALID = 2
SECTOR = 0x1000


def entry(seq):
    crc = zlib.crc32(struct.pack("<I", seq), 0xFFFFFFFF) & 0xFFFFFFFF
    return struct.pack("<I20sII", seq, b"\xff" * 20, ESP_OTA_IMG_VALID, crc)


def image(slot):
    img = bytearray(b"\xff" * (2 * SECTOR))
    img[0:32] = entry(slot)  # seq 1 -> ota_0 (app1), seq 2 -> ota_1 (app2)
    return bytes(img)


if __name__ == "__main__":
    open(sys.argv[2], "wb").write(image(int(sys.argv[1])))
