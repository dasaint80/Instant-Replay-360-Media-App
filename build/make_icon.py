"""Draws replay360.ico (no extra libraries): a dark cart-machine button with a green play
triangle and a red record dot, at 16/32/48/256 px."""
import os, struct, zlib


def png(size):
    S = size * 4                                  # 4x supersampling for smooth edges
    def inside(x, y):
        u, v = x / S, y / S
        # rounded square body
        r = 0.18
        cx, cy = min(max(u, r), 1 - r), min(max(v, r), 1 - r)
        if (u - cx) ** 2 + (v - cy) ** 2 > r * r:
            return None
        # red record dot, top-right
        if (u - 0.74) ** 2 + (v - 0.26) ** 2 < 0.11 ** 2:
            return (230, 40, 40)
        # green play triangle
        # play triangle with corners (0.28, 0.32), (0.28, 0.84), (0.72, 0.58)
        if u >= 0.28 and abs(v - 0.58) <= 0.26 * (0.72 - u) / 0.44:
            return (124, 252, 0)
        # thin light border
        if u < 0.05 or u > 0.95 or v < 0.05 or v > 0.95:
            return (90, 90, 100)
        return (28, 30, 36)
    rows = []
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            acc = [0, 0, 0, 0]
            for sy in range(4):
                for sx in range(4):
                    c = inside(x * 4 + sx + 0.5, y * 4 + sy + 0.5)
                    if c:
                        acc[0] += c[0]; acc[1] += c[1]; acc[2] += c[2]; acc[3] += 1
            n = acc[3]
            row += bytes([acc[0] // n, acc[1] // n, acc[2] // n, n * 255 // 16]) if n else b'\0\0\0\0'
        rows.append(bytes(row))
    raw = b''.join(rows)
    chunk = lambda t, d: struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', size, size, 8, 6, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(raw, 9)) + chunk(b'IEND', b''))


def ico(path, sizes=(16, 32, 48, 256)):
    imgs = [png(s) for s in sizes]
    out = struct.pack('<HHH', 0, 1, len(imgs))
    off = 6 + 16 * len(imgs)
    for s, im in zip(sizes, imgs):
        out += struct.pack('<BBBBHHII', s % 256, s % 256, 0, 0, 1, 32, len(im), off)
        off += len(im)
    open(path, 'wb').write(out + b''.join(imgs))


if __name__ == '__main__':
    ico(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'replay360.ico'))
    print('wrote replay360.ico')
