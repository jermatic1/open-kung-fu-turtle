"""Minimal DNS answers for the captive portal: every A query resolves to one address."""


def reply(query, ip):
    """Response to a raw DNS query: an A record for `ip`, or no answer for other types.

    Returns None for packets that are not a single-question standard query.
    """
    if len(query) < 17 or query[2] & 0xF8 or query[4:6] != b"\x00\x01":
        return None
    end = 12
    while end < len(query) and query[end]:
        end += query[end] + 1
    end += 5  # zero label, qtype, qclass
    if end > len(query):
        return None
    qtype = query[end - 4:end - 2]
    answer = b""
    if qtype == b"\x00\x01":
        answer = (b"\xc0\x0c\x00\x01\x00\x01\x00\x00\x00\x3c\x00\x04"
                  + bytes(int(x) for x in ip.split(".")))
    flags = b"\x85\x80" if query[2] & 0x01 else b"\x84\x80"
    counts = b"\x00\x01" + (b"\x00\x01" if answer else b"\x00\x00") + b"\x00\x00\x00\x00"
    return query[:2] + flags + counts + query[12:end] + answer
