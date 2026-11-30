#!/usr/bin/env python3
"""
import360.py - put MP3/WAV (any audio FFmpeg can read) onto a 360 Systems
Instant Replay disk image (ZuluSCSI HD1_512.hda) as 48K Linear cuts.

  python import360.py list    G:\\HD1_512.hda
  python import360.py import  G:\\HD1_512.hda song.mp3 [--name INTRO] [--index 5]
  python import360.py rename  G:\\HD1_512.hda 1 "PRICE IS RIGHT"
  python import360.py level   G:\\HD1_512.hda [3 7 ...] [--lufs -23] [--peak -8]
  python import360.py extract G:\\HD1_512.hda 1 out.wav
  python import360.py backup  G:\\HD1_512.hda D:\\backups\\today
  python import360.py restore G:\\HD1_512.hda D:\\backups\\today\\HD1_512.hda
  python import360.py undo    G:\\HD1_512.hda G:\\HD1_512.hda.undo-<time>.bin

Every import first saves the sectors it is about to change to an .undo file next
to the image, so the 'undo' command puts the disk back exactly as it was.

Disk layout (reverse-engineered from a DR-552, firmware 2.035; see notes):
  sector 0          superblock, bytes 0-2 = sector count used by the 360
  sectors 1..24     allocation bitmap, 1 bit per 64-sector (32 KB) unit, MSB first
  0x400 / 0x401     directory "0": header / 32-byte entries (name, 4-byte sector ptr)
  0x480             $$TRASH$$ file: free-space extent list
  cut file at H     H: file header (size, extents); H+1..H+2: CART header; H+3..: audio
  audio             48 kHz stereo, signed 16-bit big-endian, interleaved
"""
import argparse, base64, glob, os, re, shutil, struct, subprocess, sys, time, zlib
import wifi360

SEC = 512
UNIT = 64                     # sectors per allocation unit
FIRST_CUT_SECTOR = 0x80000    # the 360 never puts cuts below this
DIR0_HDR = 0x400
TRASH_HDR = 0x480
BITMAP_FIRST, BITMAP_SECTORS = 1, 24
RATE = 48000
NAME_MAX = 15
APP_VERSION = '1.2.0'
FROZEN = getattr(sys, 'frozen', False)          # running as the packaged Replay360.exe
APP_DIR = os.path.dirname(sys.executable if FROZEN else os.path.abspath(__file__))
BUNDLE_DIR = getattr(sys, '_MEIPASS', APP_DIR)  # where bundled files (ffmpeg.exe) are unpacked


def data_dir(*parts):
    """the app's working folders. The original PC keeps its E:\\Here folders; any other PC
    uses Documents\\Replay360\\clips, backups, undo"""
    legacy = {'undo': os.path.join(r'E:\Here\instant-replay', 'undo'),
              'clips': r'E:\Here\360 clips', 'backups': r'E:\Here\360 backups'}
    if parts and parts[0] in legacy and os.path.isdir(legacy[parts[0]]):
        return legacy[parts[0]]
    docs = os.path.join(os.path.expanduser('~'), 'Documents')
    return os.path.join(docs if os.path.isdir(docs) else os.path.expanduser('~'), 'Replay360', *parts)


UNDO_DIR = data_dir('undo')
NOWIN = {'creationflags': 0x08000000} if os.name == 'nt' else {}   # no console flash from FFmpeg

# CART header (0x400 bytes) of a Linear cut recorded by the 360 itself ("SORRY")
CART_TEMPLATE = zlib.decompress(base64.b64decode(
    'eNpzdgwKYTDSMzRgAAJGBiYGFMDCwCAjAGHCaDxAQUEhzDUo2NPfT0HBSM/A2BQowDAKUALUxQaMGZgbgbxGBgcGhmD/'
    'oKBIIgKKhZmBqZGJYzQMRwEVAQAFKQsp'))
assert len(CART_TEMPLATE) == 0x400 and CART_TEMPLATE[:4] == b'CART'
FILE_HDR_PREFIX = bytes.fromhex('03 00 00 5e 01 01 00 15 01')   # + size(4) + date(3) + extents
DATE = bytes.fromhex('5e 01 01')


def open_image(path, writable=False):
    """a local image file, or a Blaster on Wi-Fi ("wifi://replay360.local")"""
    if wifi360.is_remote(path):
        return wifi360.RemoteImage(path, writable)
    return open(path, 'r+b' if writable else 'rb')


def image_size(path):
    if wifi360.is_remote(path):
        return wifi360.RemoteImage(path).size
    return os.path.getsize(path)


def image_basename(path, f=None):
    if wifi360.is_remote(path):
        return (f.name if f is not None else wifi360.RemoteImage(path).name)
    return os.path.basename(path)


def sync_image(f):
    """make writes durable: fsync a local file; upload the pending patch for Wi-Fi"""
    if hasattr(f, 'commit'):
        r = f.commit()
        if r is not None:
            print(f'sent to the Blaster over Wi-Fi: {f.pending_sectors()} sectors waiting. '
                  'POWER-CYCLE THE 360 to apply them.')
    else:
        f.flush(); os.fsync(f.fileno())


class Disk:
    def __init__(self, path, writable=False):
        self.path = path
        try:
            self.f = open_image(path, writable)
        except wifi360.DeviceError as e:
            sys.exit(str(e))
        self.undo = {}          # sector -> original bytes
        sb = self.rd(0)
        self.sectors = int.from_bytes(sb[0:3], 'big')
        if b'UNTITLE' not in sb[:0x40] or self.rd(DIR0_HDR + 1).find(b'DSC_DEFRA') < 0:
            sys.exit(f'{path} does not look like a formatted Instant Replay disk')
        # a fresh format has no $$TRASH$$ list yet; the bitmap is the real allocation map
        self.has_trash = self.rd(TRASH_HDR + 1).find(b'$$TRASH$$') >= 0

    def rd(self, s, n=1):
        self.f.seek(s * SEC)
        return self.f.read(n * SEC)

    def wr(self, s, data, track=True):
        assert len(data) % SEC == 0
        if track:
            for k in range(len(data) // SEC):
                if s + k not in self.undo:
                    self.undo[s + k] = self.rd(s + k)
        self.f.seek(s * SEC)
        self.f.write(data)

    # ---- file headers -------------------------------------------------
    @staticmethod
    def parse_hdr(h):
        size = int.from_bytes(h[9:13], 'big')
        ex, i = [], 16
        while i + 5 <= SEC:
            st, ln = int.from_bytes(h[i:i+3], 'big'), int.from_bytes(h[i+3:i+5], 'big')
            if st == 0 and ln == 0:
                break
            ex.append([st, ln]); i += 5
        return size, ex

    @staticmethod
    def build_hdr(base, size, extents):
        h = bytearray(base[:16]) if base else bytearray(FILE_HDR_PREFIX + b'\0' * 4 + DATE)
        h[9:13] = size.to_bytes(4, 'big')
        if len(extents) > (SEC - 16) // 5:
            raise ValueError('too many extents')
        for st, ln in extents:
            h += st.to_bytes(3, 'big') + ln.to_bytes(2, 'big')
        return bytes(h) + b'\0' * (SEC - len(h))

    # ---- bitmap -------------------------------------------------------
    def bitmap(self):
        return bytearray(self.rd(BITMAP_FIRST, BITMAP_SECTORS))

    def find_free(self, units):
        bm = self.bitmap()
        last_unit = self.sectors // UNIT
        u = FIRST_CUT_SECTOR // UNIT
        run = 0
        while u < last_unit:
            if bm[u // 8] & (0x80 >> (u % 8)):
                run = 0
            else:
                run += 1
                if run == units:
                    return u - units + 1
            u += 1
        return None

    def mark_used(self, first_unit, units):
        bm = self.bitmap()
        for u in range(first_unit, first_unit + units):
            bm[u // 8] |= 0x80 >> (u % 8)
        self.wr(BITMAP_FIRST, bytes(bm))

    # ---- free-space list ($$TRASH$$) ----------------------------------
    def carve_trash(self, a, b):
        """remove sectors [a, b) from the $$TRASH$$ free list"""
        if not self.has_trash:
            return
        h = self.rd(TRASH_HDR)
        _, ex = self.parse_hdr(h)
        out = []
        maxn = (SEC - 16) // 5
        for st, ln in ex:
            en = st + ln
            if en <= a or st >= b:
                out.append([st, ln]); continue
            if st < a:
                out.append([st, a - st])
            if en > b:
                out.append([b, en - b])
        if len(out) > maxn:          # list full: drop the smallest pieces (space is still free in the bitmap)
            out.sort(key=lambda e: -e[1]); out = out[:maxn]
        total = sum(l for _, l in out) * SEC
        self.wr(TRASH_HDR, self.build_hdr(h, total & ~0xFFFF, out))

    # ---- directory "0" ------------------------------------------------
    def dir0(self):
        h = self.rd(DIR0_HDR)
        size, ex = self.parse_hdr(h)
        start, nsec = ex[0]
        data = bytearray(self.rd(start, nsec))
        return h, size, start, data

    def cuts(self):
        _, size, _, data = self.dir0()
        out = []
        for i in range(0, size, 32):
            e = data[i:i+32]
            if not e[0]:
                continue
            name = bytearray()
            for c in e[:28]:
                if c == 0: break
                name.append(c & 0x7F)
                if c & 0x80: break
            name = name.decode('ascii', 'replace')
            if name.isdigit():
                out.append((int(name), int.from_bytes(e[28:32], 'big'), i))
        return out

    def add_dir_entry(self, index, sector):
        h, size, start, data = self.dir0()
        slot = None
        for i in range(0, size, 32):
            if data[i] == 0 and i >= 64:
                slot = i; break
        if slot is None:
            slot = size
            if slot + 32 > len(data):
                sys.exit('directory "0" is full')
            size += 32
        name = f'{index:03d}'.encode()
        e = bytearray(32)
        e[:3] = name; e[2] |= 0x80
        e[28:32] = sector.to_bytes(4, 'big')
        data[slot:slot+32] = e
        sec = start + slot // SEC
        self.wr(sec, bytes(data[(slot // SEC) * SEC:(slot // SEC + 1) * SEC]))
        hh = bytearray(h); hh[9:13] = size.to_bytes(4, 'big')
        self.wr(DIR0_HDR, bytes(hh))

    def save_undo(self):
        # kept on the PC, never on the SD card (ZuluSCSI scans the card for HD* image files)
        os.makedirs(UNDO_DIR, exist_ok=True)
        base = os.path.join(UNDO_DIR, image_basename(self.path, self.f))
        stamp, n = time.strftime("%Y%m%d-%H%M%S"), 1
        p = f'{base}.undo-{stamp}.bin'
        while os.path.exists(p):         # several imports in the same second
            n += 1; p = f'{base}.undo-{stamp}-{n}.bin'
        with open(p, 'wb') as u:
            for s, b in sorted(self.undo.items()):
                u.write(struct.pack('>Q', s) + b)
        return p


def cut_info(d, sector):
    h = d.rd(sector)
    size, ex = d.parse_hdr(h)
    cart = d.rd(sector + 1, 2)
    name = cart[0x182:0x1AA].split(b'\0')[0].decode('ascii', 'replace').rstrip()
    linear = cart[0x17D] & 0x80 != 0
    alen = int.from_bytes(cart[0x20:0x24], 'big')
    secs = alen / 4 / RATE if linear else int.from_bytes(cart[0x176:0x17A], 'big') * 512 / RATE
    return name, linear, alen, secs


def find_ffmpeg():
    for p in (os.path.join(BUNDLE_DIR, 'ffmpeg.exe'), os.path.join(APP_DIR, 'ffmpeg.exe')):
        if os.path.isfile(p):                      # the copy shipped with Replay360.exe
            return p
    p = shutil.which('ffmpeg')
    if p:
        return p
    hits = glob.glob(os.path.expandvars(r'%LOCALAPPDATA%\Microsoft\WinGet\Packages\*FFmpeg*\**\bin\ffmpeg.exe'), recursive=True)
    if hits:
        return hits[0]
    sys.exit('FFmpeg not found (install with: winget install Gyan.FFmpeg)')


def clean_name(n):
    n = ''.join(c for c in n.upper() if c.isalnum() or c in ' _-.')
    return n[:NAME_MAX].strip() or 'IMPORT'


def name_from_file(path):
    """default cut name from a file name: 'mixkit-cartoon-toy-whistle-616.wav' -> 'CARTOON TOY WHI'"""
    n = os.path.splitext(os.path.basename(path))[0]
    n = re.sub(r'^(mixkit|freesound|pixabay|zapsplat)[-_ ]+', '', n, flags=re.I)
    n = re.sub(r'[-_ ]+\d{2,}$', '', n)          # trailing download ids like -616
    n = re.sub(r'[-_]+', ' ', n)
    return clean_name(re.sub(r'\s+', ' ', n))


def cmd_list(a):
    d = Disk(a.image)
    bm = d.bitmap()
    free = sum(1 for u in range(FIRST_CUT_SECTOR // UNIT, d.sectors // UNIT) if not bm[u // 8] & (0x80 >> (u % 8)))
    print(f'{a.image}: {d.sectors * SEC / 1e9:.3f} GB disk, {free * UNIT * SEC / 1e9:.3f} GB free '
          f'(~{free * UNIT * SEC / (RATE * 4) / 60:.0f} min of 48K Linear)')
    cuts = sorted(d.cuts())
    if not cuts:
        print('  no cuts')
    for idx, sec, _ in cuts:
        name, lin, alen, secs = cut_info(d, sec)
        print(f'  {idx:03d}  {name:<15}  {"48K Linear" if lin else "AC-2      "}  {secs:7.2f} s  @ sector {sec:#x}')


def convert(ff, path, gain_db=0.0):
    """any audio -> 48 kHz stereo s16be PCM, optional fixed level trim in dB"""
    af = ['-af', f'volume={gain_db:.2f}dB'] if gain_db else []
    r = subprocess.run([ff, '-v', 'error', '-i', path, '-vn', *af, '-ac', '2', '-ar', str(RATE),
                        '-f', 's16be', '-acodec', 'pcm_s16be', '-'], capture_output=True,
                       stdin=subprocess.DEVNULL, **NOWIN)      # a windowed .exe has no stdin to inherit
    if r.returncode or not r.stdout:
        sys.exit('FFmpeg could not read the file:\n' + r.stderr.decode(errors='replace'))
    return r.stdout


def measure(ff, pcm):
    """integrated loudness (LUFS) and sample peak (dBFS) of 48k stereo s16be PCM"""
    r = subprocess.run([ff, '-hide_banner', '-nostats', '-f', 's16be', '-ar', str(RATE), '-ac', '2', '-i', '-',
                        '-af', 'ebur128=peak=sample', '-f', 'null', '-'], input=pcm, capture_output=True, **NOWIN)
    t = r.stderr.decode(errors='replace')
    t = t[t.rfind('Summary:'):]
    num = lambda pat: (lambda mm: float(mm.group(1)) if mm and mm.group(1) != '-inf' else None)(re.search(pat, t))
    return num(r'I:\s+(-?[\d.]+|-inf) LUFS'), num(r'Peak:\s+(-?[\d.]+|-inf) dBFS')


def level_pcm(ff, pcm, lufs, ceiling):
    """bring PCM to `lufs` loudness with sample peaks held at or below `ceiling` dBFS; same length out"""
    I, P = measure(ff, pcm)
    if I is None or I < -70:                 # silence: leave alone
        return pcm, I, P, 0.0
    gain = lufs - I
    lim = 10 ** (ceiling / 20)
    for attempt in range(2):
        af = f'volume={gain:.2f}dB'
        limited = P is not None and P + gain > ceiling   # only limit the clips whose peaks would go over
        if limited:
            af += f',alimiter=limit={lim:.5f}:level=0:latency=1:attack=2:release=60'
        r = subprocess.run([ff, '-v', 'error', '-f', 's16be', '-ar', str(RATE), '-ac', '2', '-i', '-', '-af', af,
                            '-f', 's16be', '-acodec', 'pcm_s16be', '-'], input=pcm, capture_output=True, **NOWIN)
        if r.returncode or not r.stdout:
            sys.exit('FFmpeg level processing failed:\n' + r.stderr.decode(errors='replace'))
        out = r.stdout[:len(pcm)]
        out += b'\0' * (len(pcm) - len(out))
        if not limited:
            break
        I2, _ = measure(ff, out)              # limiting lowers loudness a little: make it up once
        if I2 is None or abs(lufs - I2) < 0.3:
            break
        gain += min(lufs - I2, 6.0)
    return out, I, P, gain


def cmd_level(a):
    """make every (or the chosen) 48K Linear cut the same loudness, in place; one undo file"""
    ff = find_ffmpeg()
    d = Disk(a.image, writable=True)
    pick = set(a.index or [])
    done = 0
    for idx, H, _ in sorted(d.cuts()):
        if pick and idx not in pick:
            continue
        name, lin, alen, _ = cut_info(d, H)
        if not lin:
            print(f'  {idx:03d}  {name:<15}  AC-2, skipped'); continue
        nsec = -(-alen // SEC)
        old = d.rd(H + 3, nsec)
        new, I, P, gain = level_pcm(ff, old[:alen], a.lufs, a.peak)
        if I is None or I < -70:
            print(f'  {idx:03d}  {name:<15}  silent, skipped'); continue
        I2, P2 = measure(ff, new)
        for k in range(nsec):
            d.undo.setdefault(H + 3 + k, old[k * SEC:(k + 1) * SEC])
        d.wr(H + 3, new + old[alen:], track=False)
        done += 1
        print(f'  {idx:03d}  {name:<15}  {I:6.1f} LUFS / peak {P:5.1f}  ->  {I2:6.1f} LUFS / peak {P2:5.1f}'
              f'  ({gain:+.1f} dB)')
    if not done:
        sys.exit('no cuts changed')
    sync_image(d.f)
    up = d.save_undo()
    print(f'leveled {done} cut(s) to {a.lufs:g} LUFS, peaks <= {a.peak:g} dBFS')
    print(f'undo file: {up}')


MATCH_LUFS, MATCH_PEAK = -23.0, -8.0     # the level every cut is matched to (sounds right on the 360)


def prepare(ff, a):
    """convert a.audio to cut PCM; with a.match, bring it to the shared level (+ a.gain as an offset)"""
    g = getattr(a, 'gain', 0.0) or 0.0
    if not getattr(a, 'match', False):
        return convert(ff, a.audio, g), (f'level {g:+g} dB' if g else '')
    pcm, I, _, _ = level_pcm(ff, convert(ff, a.audio), MATCH_LUFS + g, MATCH_PEAK)
    if I is None or I < -70:
        return pcm, 'silent, level unchanged'
    I2, P2 = measure(ff, pcm)
    return pcm, f'level matched {I:.1f} -> {I2:.1f} LUFS, peak {P2:.1f} dBFS'


def cmd_import(a):
    ff = find_ffmpeg()
    name = clean_name(a.name) if a.name else name_from_file(a.audio)
    pcm, lvl = prepare(ff, a)
    pad = (-len(pcm)) % 2048                # whole 512-sample blocks
    pcm += b'\0' * pad
    blocks = len(pcm) // 2048

    d = Disk(a.image, writable=True)
    used = {i for i, _, _ in d.cuts()}
    if a.index is not None:
        if a.index in used:
            sys.exit(f'index {a.index:03d} is already used')
        index = a.index
    else:
        index = next(i for i in range(100) if i not in used)
    total_sectors = 3 + len(pcm) // SEC
    units = -(-total_sectors // UNIT)
    u0 = d.find_free(units)
    if u0 is None:
        sys.exit('not enough free space on the disk')
    H = u0 * UNIT
    nsec = units * UNIT

    # 1. audio, 2. CART header, 3. file header (audio area was free: not saved for undo)
    d.wr(H + 3, pcm, track=False)
    cart = bytearray(CART_TEMPLATE)
    cart[0x20:0x24] = len(pcm).to_bytes(4, 'big')
    cart[0x28:0x2C] = len(pcm).to_bytes(4, 'big')
    cart[0x176:0x17A] = (blocks - 1).to_bytes(4, 'big')
    cart[0x182:0x1AA] = b'\0' * 0x28
    nb = name.encode('ascii')
    cart[0x182:0x182 + len(nb)] = nb
    d.wr(H + 1, bytes(cart))
    extents, pos, rem, first = [], H + 1, nsec - 1, True
    while rem:
        ln = min(rem, 0xFFFF if first else 0xFFC0)
        extents.append((pos, ln)); pos += ln; rem -= ln; first = False
    d.wr(H, d.build_hdr(None, 0x400 + len(pcm), extents))
    # 4. allocation + free list, 5. directory entry
    d.mark_used(u0, units)
    d.carve_trash(H, H + nsec)
    d.add_dir_entry(index, H)
    sync_image(d.f)
    up = d.save_undo()
    print(f'imported "{name}" as cut {index:03d}: {len(pcm) / 4 / RATE:.2f} s, 48K Linear'
          + (f', {lvl}' if lvl else '') + ', '
          f'sector {H:#x} ({units} units)')
    print(f'undo file: {up}')


def cmd_replace(a):
    """replace the audio of an existing cut in place (same number, name, hot-keys)"""
    ff = find_ffmpeg()
    pcm, lvl = prepare(ff, a)
    pcm += b'\0' * ((-len(pcm)) % 2048)
    d = Disk(a.image, writable=True)
    hit = [s for i, s, _ in d.cuts() if i == a.index]
    if not hit:
        sys.exit(f'no cut {a.index:03d}')
    H = hit[0]
    name, lin, alen, _ = cut_info(d, H)
    if not lin:
        sys.exit(f'cut {a.index:03d} ({name}) is AC-2; only 48K Linear cuts can be replaced')
    hdr = d.rd(H)
    _, ex = d.parse_hdr(hdr)
    room = (sum(l for _, l in ex) - 2) * SEC          # extents cover CART (2 sectors) + audio
    if len(pcm) > room:
        sys.exit(f'new audio ({len(pcm) / 4 / RATE:.2f} s) is longer than the space cut {a.index:03d} has '
                 f'({room / 4 / RATE:.2f} s); import it as a new cut instead')
    old_secs = -(-alen // SEC)
    for k in range(0, max(old_secs, len(pcm) // SEC), 2048):   # save old audio for undo
        n = min(2048, max(old_secs, len(pcm) // SEC) - k)
        for j in range(n):
            d.undo.setdefault(H + 3 + k + j, d.rd(H + 3 + k + j))
    d.wr(H + 3, pcm, track=False)
    if len(pcm) < old_secs * SEC:
        d.wr(H + 3 + len(pcm) // SEC, b'\0' * (old_secs * SEC - len(pcm)), track=False)
    cart = bytearray(d.rd(H + 1, 2))
    cart[0x20:0x24] = len(pcm).to_bytes(4, 'big')
    cart[0x28:0x2C] = len(pcm).to_bytes(4, 'big')
    cart[0x176:0x17A] = (len(pcm) // 2048 - 1).to_bytes(4, 'big')
    d.wr(H + 1, bytes(cart))
    h = bytearray(hdr); h[9:13] = (0x400 + len(pcm)).to_bytes(4, 'big')
    d.wr(H, bytes(h))
    sync_image(d.f)
    up = d.save_undo()
    print(f'replaced audio of cut {a.index:03d} "{name}": {len(pcm) / 4 / RATE:.2f} s'
          + (f', {lvl}' if lvl else ''))
    print(f'undo file: {up}')


def cmd_rename(a):
    """change a cut's name (what the 360 shows on screen); audio, number and hot-keys stay"""
    new = clean_name(a.name)
    d = Disk(a.image, writable=True)
    hit = [s for i, s, _ in d.cuts() if i == a.index]
    if not hit:
        sys.exit(f'no cut {a.index:03d}')
    H = hit[0]
    old, _, _, _ = cut_info(d, H)
    cart = bytearray(d.rd(H + 1, 2))
    if cart[:4] != b'CART':
        sys.exit(f'cut {a.index:03d} has no CART header; not renaming')
    # same layout the 360 writes itself ("NEW_000" + spaces to 15 chars, then zeros)
    cart[0x182:0x1AA] = b'\0' * 0x28
    cart[0x182:0x182 + NAME_MAX] = new.encode('ascii').ljust(NAME_MAX, b' ')
    d.wr(H + 1, bytes(cart))
    sync_image(d.f)
    up = d.save_undo()
    print(f'renamed cut {a.index:03d}: "{old}" -> "{new}"')
    print(f'undo file: {up}')


META_SECTORS = 0x2000     # superblock, bitmap and directories all live below sector 0x441


def used_ranges(d):
    """(first sector, count) of everything that holds data: the metadata area + units marked used
    in the bitmap. Free space is never read by the 360, so this is all a backup needs."""
    bm = d.bitmap()
    out = [[0, META_SECTORS]]
    for u in range(META_SECTORS // UNIT, d.sectors // UNIT):
        if bm[u // 8] & (0x80 >> (u % 8)):
            s = u * UNIT
            if out[-1][0] + out[-1][1] == s:
                out[-1][1] += UNIT
            else:
                out.append([s, UNIT])
    return out


def copy_ranges(src, dst, ranges, chunk=2048):
    done = 0
    for s, n in ranges:
        for k in range(0, n, chunk):
            m = min(chunk, n - k)
            src.seek((s + k) * SEC); data = src.read(m * SEC)
            dst.seek((s + k) * SEC); dst.write(data)
            done += len(data)
    return done


def cmd_backup(a):
    """back up only the used parts of the image (fast even over the ZuluSCSI's slow USB).
    The result is a full-size image: free space is zeros, which the 360 never reads."""
    t0 = time.time()
    d = Disk(a.image)
    ranges = used_ranges(d)
    size = d.f.size if wifi360.is_remote(a.image) else os.path.getsize(a.image)
    os.makedirs(a.dest, exist_ok=True)
    out = os.path.join(a.dest, image_basename(a.image, d.f))
    with open(out, 'wb') as f:
        f.truncate(size)
        n = copy_ranges(d.f, f, ranges)
    ini = '' if wifi360.is_remote(a.image) else os.path.join(os.path.dirname(os.path.abspath(a.image)), 'zuluscsi.ini')
    if ini and os.path.isfile(ini):
        shutil.copy2(ini, a.dest)
    print(f'backed up {n / 1e6:.1f} MB in use ({len(ranges)} areas) of a {size / 1e9:.2f} GB image '
          f'in {time.time() - t0:.0f} s -> {out}')


def cmd_restore(a):
    """put a backup back: writes the backup's used areas (and its bitmap, which frees everything else)"""
    t0 = time.time()
    b = Disk(a.backup)
    if os.path.getsize(a.backup) != image_size(a.image):
        sys.exit('backup and image are different sizes; not restoring')
    ranges = used_ranges(b)
    with open_image(a.image, True) as f:
        n = copy_ranges(b.f, f, ranges)
        sync_image(f)
    print(f'restored {n / 1e6:.1f} MB from {a.backup} in {time.time() - t0:.0f} s')


def cmd_extract(a):
    d = Disk(a.image)
    hit = [s for i, s, _ in d.cuts() if i == a.index]
    if not hit:
        sys.exit(f'no cut {a.index:03d}')
    name, lin, alen, _ = cut_info(d, hit[0])
    if not lin:
        sys.exit(f'cut {a.index:03d} ({name}) is AC-2 compressed; only 48K Linear cuts can be extracted')
    pcm = d.rd(hit[0] + 3, -(-alen // SEC))[:alen]
    r = subprocess.run([find_ffmpeg(), '-v', 'error', '-y', '-f', 's16be', '-ar', str(RATE), '-ac', '2',
                        '-i', '-', a.out], input=pcm, capture_output=True, **NOWIN)
    if r.returncode:
        sys.exit('FFmpeg failed')
    print(f'wrote {a.out} ({name}, {alen / 4 / RATE:.2f} s)')


def cmd_undo(a):
    d = Disk(a.image, writable=True)
    raw = open(a.undofile, 'rb').read()
    rec = 8 + SEC
    for i in range(0, len(raw), rec):
        s = struct.unpack('>Q', raw[i:i+8])[0]
        d.wr(s, raw[i+8:i+rec], track=False)
    sync_image(d.f)
    print(f'restored {len(raw) // rec} sectors')


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = p.add_subparsers(dest='cmd', required=True)
    s = sp.add_parser('list'); s.add_argument('image'); s.set_defaults(fn=cmd_list)
    s = sp.add_parser('import'); s.add_argument('image'); s.add_argument('audio')
    s.add_argument('--name'); s.add_argument('--index', type=int)
    s.add_argument('--gain', type=float, default=0.0, help='level trim in dB, e.g. -6 (offset from the matched level)')
    s.add_argument('--no-match', dest='match', action='store_false',
                   help='do not match the level to the other cuts (-23 LUFS)')
    s.set_defaults(fn=cmd_import)
    s = sp.add_parser('replace'); s.add_argument('image'); s.add_argument('index', type=int); s.add_argument('audio')
    s.add_argument('--gain', type=float, default=0.0, help='level trim in dB, e.g. -6 (offset from the matched level)')
    s.add_argument('--no-match', dest='match', action='store_false',
                   help='do not match the level to the other cuts (-23 LUFS)')
    s.set_defaults(fn=cmd_replace)
    s = sp.add_parser('level', help='make cuts the same loudness'); s.add_argument('image')
    s.add_argument('index', type=int, nargs='*', help='cut numbers (default: all)')
    s.add_argument('--lufs', type=float, default=MATCH_LUFS, help='target loudness, default -23 (EBU R128)')
    s.add_argument('--peak', type=float, default=MATCH_PEAK, help='peak ceiling in dBFS, default -8')
    s.set_defaults(fn=cmd_level)
    s = sp.add_parser('backup', help='back up the used parts of the image to a folder')
    s.add_argument('image'); s.add_argument('dest'); s.set_defaults(fn=cmd_backup)
    s = sp.add_parser('restore', help='write a backup made by "backup" (or a full copy) back to the image')
    s.add_argument('image'); s.add_argument('backup'); s.set_defaults(fn=cmd_restore)
    s = sp.add_parser('rename'); s.add_argument('image'); s.add_argument('index', type=int)
    s.add_argument('name', help='new name, max 15 characters (A-Z 0-9 space _ - .)'); s.set_defaults(fn=cmd_rename)
    s = sp.add_parser('extract'); s.add_argument('image'); s.add_argument('index', type=int)
    s.add_argument('out'); s.set_defaults(fn=cmd_extract)
    s = sp.add_parser('undo'); s.add_argument('image'); s.add_argument('undofile'); s.set_defaults(fn=cmd_undo)
    a = p.parse_args()
    a.fn(a)


if __name__ == '__main__':
    main()
