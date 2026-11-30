"""
mock_blaster.py - a stand-in for a ZuluSCSI Blaster running the Replay360 Wi-Fi firmware.

Serves a local disk image over the same HTTP API and applies patches with the same rules as
src/ZuluSCSI_r360.cpp, so Replay360's Wi-Fi mode can be tested without hardware.

  python tests/mock_blaster.py IMAGE_DIR [--port 8360] [--key SECRET]

IMAGE_DIR plays the SD card root (HD1_512.hda, R360PTCH.BIN, R360RSLT.TXT).
POST /mock/power-cycle simulates the 360 being switched off and on (applies a pending patch).
"""
import argparse, json, os, struct, threading, zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

SEC = 512
HDR = 56
MAX_RUNS = 256
MAX_READ = 128


class Card:
    def __init__(self, root, image='HD1_512.hda'):
        self.root, self.image = root, image
        self.lock = threading.Lock()

    def p(self, name):
        return os.path.join(self.root, name)

    def result(self, text):
        with open(self.p('R360RSLT.TXT'), 'w') as f:
            f.write(text + '\n')

    def reject(self, why):
        if os.path.exists(self.p('R360PTCH.REJ')):
            os.remove(self.p('R360PTCH.REJ'))
        os.replace(self.p('R360PTCH.BIN'), self.p('R360PTCH.REJ'))
        self.result('rejected: ' + why)
        return 'rejected: ' + why

    def apply_pending(self, fail_after_runs=None):
        """same steps as r360_apply_pending_patch(); fail_after_runs simulates a power loss"""
        pp = self.p('R360PTCH.BIN')
        if not os.path.exists(pp):
            return 'no patch'
        data = open(pp, 'rb').read()
        if len(data) < HDR + 4:
            return self.reject('file too short')
        if struct.unpack('>I', data[-4:])[0] != zlib.crc32(data[:-4]):
            return self.reject('checksum mismatch (incomplete upload?)')
        if data[:8] != b'R360PAT1':
            return self.reject('not a Replay360 patch')
        name = data[8:40].rstrip(b'\0').decode()
        if '/' in name or name.lower() != self.image.lower():
            return self.reject(f"patch is for '{name}', configured image is '{self.image}'")
        size, nexp, nruns = struct.unpack('>QII', data[40:56])
        if nruns > MAX_RUNS:
            return self.reject('too many write runs')
        img = self.p(self.image)
        if os.path.getsize(img) != size:
            return self.reject('image size differs')
        runs, pos = [], HDR + 8 * nexp
        for _ in range(nruns):
            s, c = struct.unpack('>II', data[pos:pos + 8])
            if c == 0 or (s + c) * SEC > size:
                return self.reject('run outside the image')
            runs.append((s, c, pos + 8))
            pos += 8 + c * SEC
        if pos != len(data) - 4:
            return self.reject('bad layout')
        with open(img, 'r+b') as f:
            for i in range(nexp):
                s, want = struct.unpack('>II', data[HDR + 8 * i:HDR + 8 * i + 8])
                f.seek(s * SEC)
                have = zlib.crc32(f.read(SEC))
                if have == want:
                    continue
                new = next((zlib.crc32(data[off + (s - rs) * SEC: off + (s - rs + 1) * SEC])
                            for rs, rc, off in runs if rs <= s < rs + rc), None)
                if new is not None and have == new:
                    continue
                return self.reject(f'sector 0x{s:x} changed on the 360 since the PC read it')
            written = 0
            for i, (s, c, off) in enumerate(runs):
                if fail_after_runs is not None and i == fail_after_runs:
                    return 'power lost during apply (simulated)'
                f.seek(s * SEC)
                f.write(data[off:off + c * SEC])
                written += c
            f.flush(); os.fsync(f.fileno())
        msg = f'applied: {written} sectors in {nruns} runs, 0 ms'
        self.result(msg)
        os.remove(pp)
        return msg


def make_handler(card, key):
    class H(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.0'

        def log_message(self, *a):
            pass

        def send(self, code, body, ctype='application/json'):
            if isinstance(body, (dict, list)):
                body = json.dumps(body).encode()
            self.send_response(code)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def status(self, code, status, detail=''):
            self.send(code, {'status': status, 'detail': detail})

        def authed(self):
            if key and self.headers.get('X-R360-Key', '') != key:
                self.status(401, 'error', 'wrong or missing X-R360-Key')
                return False
            return True

        def do_GET(self):
            if not self.authed():
                return
            u = urlsplit(self.path)
            with card.lock:
                if u.path == '/r360/info':
                    res = ''
                    if os.path.exists(card.p('R360RSLT.TXT')):
                        res = open(card.p('R360RSLT.TXT')).read().strip()
                    self.send(200, {'app': 'ZuluSCSI Replay360 (mock)', 'firmware': 'mock', 'image': card.image,
                                    'size': os.path.getsize(card.p(card.image)),
                                    'pending': os.path.exists(card.p('R360PTCH.BIN')),
                                    'last_result': res, 'max_read': MAX_READ})
                elif u.path == '/r360/read':
                    q = parse_qs(u.query)
                    try:
                        s, n = int(q['s'][0], 0), int(q['n'][0], 0)
                    except (KeyError, ValueError):
                        return self.status(400, 'error', 'need s=<sector>&n=<1..128>')
                    size = os.path.getsize(card.p(card.image))
                    if not 1 <= n <= MAX_READ or (s + n) * SEC > size:
                        return self.status(400, 'error', 'bad range')
                    with open(card.p(card.image), 'rb') as f:
                        f.seek(s * SEC)
                        self.send(200, f.read(n * SEC), 'application/octet-stream')
                else:
                    self.status(404, 'error', 'unknown request')

        def do_PUT(self):
            if not self.authed():
                return
            if urlsplit(self.path).path != '/r360/patch':
                return self.status(404, 'error', 'unknown request')
            n = int(self.headers.get('Content-Length', '0'))
            body = self.rfile.read(n)
            if n < HDR + 4 or struct.unpack('>I', body[-4:])[0] != zlib.crc32(body[:-4]):
                return self.status(400, 'error', 'checksum mismatch, upload again')
            with card.lock:
                with open(card.p('R360PTCH.TMP'), 'wb') as f:
                    f.write(body)
                os.replace(card.p('R360PTCH.TMP'), card.p('R360PTCH.BIN'))
                if os.path.exists(card.p('R360RSLT.TXT')):
                    os.remove(card.p('R360RSLT.TXT'))
            self.status(200, 'pending', 'power-cycle the 360 to apply')

        def do_DELETE(self):
            if not self.authed():
                return
            with card.lock:
                had = os.path.exists(card.p('R360PTCH.BIN'))
                if had:
                    os.remove(card.p('R360PTCH.BIN'))
            self.status(200, 'cancelled' if had else 'none')

        def do_POST(self):
            if urlsplit(self.path).path == '/mock/power-cycle':
                with card.lock:
                    self.send(200, {'result': card.apply_pending()})
            else:
                self.status(404, 'error', 'unknown request')
    return H


def serve(root, port=8360, key='', image='HD1_512.hda'):
    card = Card(root, image)
    srv = ThreadingHTTPServer(('127.0.0.1', port), make_handler(card, key))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, card


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('root'); ap.add_argument('--port', type=int, default=8360); ap.add_argument('--key', default='')
    a = ap.parse_args()
    srv, _ = serve(a.root, a.port, a.key)
    print(f'mock Blaster serving {a.root} on http://127.0.0.1:{a.port}/  (Ctrl-C to stop)')
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        srv.shutdown()
