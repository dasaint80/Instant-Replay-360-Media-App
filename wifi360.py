"""
wifi360.py - talk to a ZuluSCSI Blaster running the Replay360 Wi-Fi firmware.

The Blaster serves its disk image read-only over HTTP and accepts a "patch" that it applies at the
next power-on (before the 360 sees the disk). This module makes that look like an ordinary
read/write file to import360.Disk:

  * reads come from the device (cached), with any not-yet-applied changes laid on top
  * writes go into a local overlay of pending changes
  * commit() packs ALL pending changes into one patch and uploads it, replacing the previous one

So several imports/renames can be made before power-cycling the 360: each builds on the last.
The pending overlay is saved on the PC (Documents\\Replay360\\wifi) until the device reports
that it applied (or rejected) the patch. Protocol: docs/wifi-transfer.md.
"""
import json, os, re, socket, struct, urllib.error, urllib.parse, urllib.request, zlib

SEC = 512
META_SECTORS = 0x2000        # superblock, bitmap, directories: always verified at apply time
MAX_READ = 128               # sectors per HTTP read (firmware limit)
PREFETCH = 64                # small reads fetch at least this many sectors
MAX_RUNS = 256               # firmware limit on write runs per patch
MAGIC = b'R360PAT1'


def is_remote(path):
    return isinstance(path, str) and path.lower().startswith(('wifi://', 'http://'))


def host_of(path):
    return urllib.parse.urlsplit(re.sub(r'^wifi://', 'http://', path, flags=re.I)).netloc


def base_url(path):
    return 'http://' + host_of(path)


# --------------------------------------------------------------------------- settings (keys)

def _wifi_dir():
    import import360
    d = import360.data_dir('wifi')
    os.makedirs(d, exist_ok=True)
    return d


def _settings_path():
    return os.path.join(_wifi_dir(), 'devices.json')


def saved_devices():
    try:
        with open(_settings_path()) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def remember_device(host, key=None, ip=None):
    s = saved_devices()
    entry = s.get(host, {})
    if key is not None:
        entry['key'] = key or ''
    if ip:
        entry['ip'] = ip
    s[host] = entry
    with open(_settings_path(), 'w') as f:
        json.dump(s, f, indent=1)


def key_for(host):
    return saved_devices().get(host, {}).get('key', '')


# --------------------------------------------------------------------------- HTTP

class DeviceError(Exception):
    pass


class Device:
    def __init__(self, path, key=None, timeout=20):
        self.url = base_url(path)
        self.host = host_of(path)
        self.key = key if key is not None else key_for(self.host)
        self.timeout = timeout
        self._ip_saved = False

    def _req(self, method, path, data=None):
        try:
            return self._req1(self.url, method, path, data)
        except DeviceError as e:
            # a .local name can stop resolving for a while (e.g. right after the 360 restarts):
            # fall back to the address it last had
            ip = saved_devices().get(self.host, {}).get('ip')
            if not getattr(e, 'name_failed', False) or not ip:
                raise
            port = self.host.rsplit(':', 1)[1] if ':' in self.host else ''
            self.url = f'http://{ip}' + (f':{port}' if port else '')
            return self._req1(self.url, method, path, data)

    def _remember_ip(self):
        if self._ip_saved:
            return
        self._ip_saved = True
        name = self.host.rsplit(':', 1)[0]
        if re.fullmatch(r'[\d.]+', name):
            return
        try:
            remember_device(self.host, ip=socket.gethostbyname(name))
        except OSError:
            pass

    def _req1(self, url, method, path, data=None):
        req = urllib.request.Request(url + path, data=data, method=method)
        if self.key:
            req.add_header('X-R360-Key', self.key)
        if data is not None:
            req.add_header('Content-Type', 'application/octet-stream')
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                body = r.read()
            if url == self.url:
                self._remember_ip()
            return body
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors='replace')
            try:
                detail = json.loads(detail).get('detail') or detail
            except ValueError:
                pass
            raise DeviceError(f'{self.host}: HTTP {e.code}: {detail}') from None
        except (urllib.error.URLError, OSError) as e:
            err = DeviceError(f'cannot reach {self.host} over Wi-Fi ({getattr(e, "reason", e)}). '
                              'Is the 360 powered on and the Blaster on the network?')
            err.name_failed = isinstance(getattr(e, 'reason', e), socket.gaierror)
            raise err from None

    def info(self):
        return json.loads(self._req('GET', '/r360/info'))

    def read(self, sector, n):
        data = self._req('GET', f'/r360/read?s={sector}&n={n}')
        if len(data) != n * SEC:
            raise DeviceError(f'short read from {self.host}: {len(data)} of {n * SEC} bytes')
        return data

    def put_patch(self, data):
        return json.loads(self._req('PUT', '/r360/patch', data))

    def cancel(self):
        return json.loads(self._req('DELETE', '/r360/patch'))


# --------------------------------------------------------------------------- pending changes

class Pending:
    """changes uploaded (or about to be) but not yet applied by the device; saved on the PC"""

    def __init__(self, host):
        safe = re.sub(r'[^A-Za-z0-9_.-]', '_', host)
        self.json = os.path.join(_wifi_dir(), safe + '.pending.json')
        self.bin = os.path.join(_wifi_dir(), safe + '.pending.bin')
        self.overlay = {}        # sector -> 512 bytes (new contents)
        self.expects = {}        # sector -> crc32 of the device contents the PC based its changes on
        self.image = None
        self.uploaded = False

    def load(self):
        try:
            with open(self.json) as f:
                j = json.load(f)
        except (OSError, ValueError):
            return self
        self.image, self.uploaded = j.get('image'), j.get('uploaded', False)
        self.expects = {int(k): v for k, v in j.get('expects', {}).items()}
        try:
            raw = open(self.bin, 'rb').read()
        except OSError:
            raw = b''
        rec = 4 + SEC
        for i in range(0, len(raw) - rec + 1, rec):
            self.overlay[struct.unpack('>I', raw[i:i + 4])[0]] = raw[i + 4:i + rec]
        return self

    def save(self):
        with open(self.bin, 'wb') as f:
            for s in sorted(self.overlay):
                f.write(struct.pack('>I', s) + self.overlay[s])
        with open(self.json, 'w') as f:
            json.dump({'image': self.image, 'uploaded': self.uploaded,
                       'expects': {str(k): v for k, v in self.expects.items()}}, f)

    def clear(self):
        self.overlay, self.expects, self.uploaded = {}, {}, False
        for p in (self.json, self.bin):
            try:
                os.remove(p)
            except OSError:
                pass

    def runs(self):
        """overlay as contiguous runs, highest sectors first (audio before metadata)"""
        out = []
        for s in sorted(self.overlay):
            if out and out[-1][0] + len(out[-1][1]) == s:
                out[-1][1].append(self.overlay[s])
            else:
                out.append([s, [self.overlay[s]]])
        return [(s, b''.join(parts)) for s, parts in sorted(out, key=lambda r: -r[0])]


def build_patch(image, size, expects, runs):
    if len(runs) > MAX_RUNS:
        raise DeviceError(f'too many separate changes ({len(runs)}) for one Wi-Fi patch; '
                          'power-cycle the 360 to apply what is waiting, then continue')
    body = bytearray(MAGIC + image.encode('ascii')[:32].ljust(32, b'\0'))
    body += struct.pack('>QII', size, len(expects), len(runs))
    for s in sorted(expects):
        body += struct.pack('>II', s, expects[s])
    for s, data in runs:
        body += struct.pack('>II', s, len(data) // SEC) + data
    return bytes(body) + struct.pack('>I', zlib.crc32(body))


# --------------------------------------------------------------------------- file-like image

class RemoteImage:
    """file-like view of the Blaster's disk image: device contents + pending changes"""

    def __init__(self, path, writable=False, key=None):
        self.dev = Device(path, key)
        self.info = self.dev.info()
        self.name = self.info['image']
        self.size = int(self.info['size'])
        self.writable = writable
        self.cache = {}
        self.pos = 0
        self.dirty = False
        self.pending = Pending(self.dev.host).load()
        self.last_result = self.info.get('last_result', '')
        # the device no longer holds our patch: it was applied, rejected or cancelled
        if self.pending.uploaded and not self.info.get('pending'):
            self.pending.clear()
        if self.pending.image and self.pending.image != self.name:
            self.pending.clear()
        self.pending.image = self.name

    # file API used by import360 -------------------------------------------------------
    def seek(self, off, whence=0):
        self.pos = off if whence == 0 else (self.pos + off if whence == 1 else self.size + off)
        return self.pos

    def tell(self):
        return self.pos

    def read(self, n):
        n = max(0, min(n, self.size - self.pos))
        if n == 0:
            return b''
        assert self.pos % SEC == 0 and n % SEC == 0, 'Wi-Fi reads must be whole sectors'
        s0, cnt = self.pos // SEC, n // SEC
        self._fetch(s0, cnt)
        expect = cnt <= 3
        out = bytearray()
        for s in range(s0, s0 + cnt):
            if s in self.pending.overlay:
                out += self.pending.overlay[s]
            else:
                b = self.cache[s]
                out += b
                if (expect or s < META_SECTORS) and s not in self.pending.expects:
                    self.pending.expects[s] = zlib.crc32(b)
        self.pos += n
        return bytes(out)

    def write(self, data):
        if not self.writable:
            raise OSError('image opened read-only')
        assert self.pos % SEC == 0 and len(data) % SEC == 0
        s0 = self.pos // SEC
        for k in range(len(data) // SEC):
            self.pending.overlay[s0 + k] = bytes(data[k * SEC:(k + 1) * SEC])
        self.pos += len(data)
        self.dirty = True
        return len(data)

    def flush(self):
        pass

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # ------------------------------------------------------------------------------------
    def _fetch(self, s0, cnt):
        missing = [s for s in range(s0, s0 + cnt) if s not in self.cache and s not in self.pending.overlay]
        if not missing:
            return
        last_sector = self.size // SEC
        i = 0
        while i < len(missing):
            start = missing[i]
            n = 1
            while i + n < len(missing) and missing[i + n] == start + n and n < MAX_READ:
                n += 1
            want = min(max(n, PREFETCH), MAX_READ, last_sector - start)
            data = self.dev.read(start, want)
            for k in range(want):
                self.cache.setdefault(start + k, data[k * SEC:(k + 1) * SEC])
            i += n

    def commit(self):
        """upload every pending change as one patch (replaces any earlier upload)"""
        if not self.dirty:
            return None
        patch = build_patch(self.name, self.size, self.pending.expects, self.pending.runs())
        r = self.dev.put_patch(patch)
        self.pending.uploaded = True
        self.pending.save()
        self.dirty = False
        return r

    def cancel(self):
        r = self.dev.cancel()
        self.pending.clear()
        return r

    def pending_sectors(self):
        return len(self.pending.overlay)
