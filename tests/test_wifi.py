"""
End-to-end test of Replay360's Wi-Fi mode against tests/mock_blaster.py.

  python tests/test_wifi.py SOURCE_IMAGE CLIP_A CLIP_B

SOURCE_IMAGE is copied twice (never modified). Every scenario does the same operations over
Wi-Fi and directly on a local copy, and requires the two disks to end up identical.
"""
import argparse, contextlib, hashlib, io, os, shutil, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE)); sys.path.insert(0, HERE)
import import360 as m
import wifi360
import mock_blaster

ns = argparse.Namespace
PORT = 8361
URL = f'wifi://127.0.0.1:{PORT}'
failures = []


def check(cond, what):
    print(('  PASS  ' if cond else '  FAIL  ') + what)
    if not cond:
        failures.append(what)


def quiet(fn, **kw):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            fn(ns(**kw))
        except SystemExit as e:
            return False, buf.getvalue() + str(e.code)
    return True, buf.getvalue()


def digest(path):
    d = m.Disk(path)
    h = hashlib.sha256()
    for s, n in m.used_ranges(d):
        d.f.seek(s * 512); h.update(d.f.read(n * 512))
    cuts = sorted((i, m.cut_info(d, sec)[0]) for i, sec, _ in d.cuts())
    d.f.close()
    return h.hexdigest(), cuts


def fresh(work, src):
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(os.path.join(work, 'card')); os.makedirs(os.path.join(work, 'local'))
    shutil.copyfile(src, os.path.join(work, 'card', 'HD1_512.hda'))
    shutil.copyfile(src, os.path.join(work, 'local', 'HD1_512.hda'))
    wifi360.Pending(f'127.0.0.1:{PORT}').clear()
    return os.path.join(work, 'card'), os.path.join(work, 'local', 'HD1_512.hda')


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('source'); ap.add_argument('clip_a'); ap.add_argument('clip_b')
    a = ap.parse_args()
    work = tempfile.mkdtemp(prefix='r360wifi-')
    undo_before = set(os.listdir(m.UNDO_DIR)) if os.path.isdir(m.UNDO_DIR) else set()
    try:
        # ---------------------------------------------------------------- 1. several changes, one power-cycle
        print('1. import + rename + import over Wi-Fi, then power-cycle')
        card, local = fresh(work, a.source)
        srv, mock = mock_blaster.serve(card, PORT)
        ok, out = quiet(m.cmd_list, image=URL)
        check(ok and out.count(' s  @ sector') == len(digest(local)[1]), 'list over Wi-Fi shows every cut')
        before_card = digest(os.path.join(card, 'HD1_512.hda'))
        for img in (URL, local):
            r1 = quiet(m.cmd_import, image=img, audio=a.clip_a, name='WIFI A', index=None, gain=0.0, match=True)
            r2 = quiet(m.cmd_rename, image=img, index=2, name='RENAMED OVERAIR')
            r3 = quiet(m.cmd_import, image=img, audio=a.clip_b, name='WIFI B', index=None, gain=-3.0, match=True)
            check(r1[0] and r2[0] and r3[0], f'operations succeed on {"Wi-Fi" if img == URL else "local copy"}')
        check(digest(os.path.join(card, 'HD1_512.hda')) == before_card, 'card image untouched until power-cycle')
        ok, out = quiet(m.cmd_list, image=URL)
        check('WIFI A' in out and 'WIFI B' in out and 'RENAMED OVERAIR' in out,
              'Wi-Fi listing already shows the waiting changes')
        res = mock.apply_pending()
        check(res.startswith('applied'), f'power-cycle applies the patch ({res})')
        check(digest(os.path.join(card, 'HD1_512.hda')) == digest(local), 'card == local copy, byte for byte')
        ok, out = quiet(m.cmd_list, image=URL)
        check(ok and 'WIFI B' in out, 'after apply, Wi-Fi view reads the real card')
        check(not wifi360.Pending(f'127.0.0.1:{PORT}').load().overlay, 'PC forgot the applied changes')
        srv.shutdown(); srv.server_close()

        # ---------------------------------------------------------------- 2. 360 changed the disk meanwhile
        print('2. the 360 changes the disk before the power-cycle')
        card, local = fresh(work, a.source)
        srv, mock = mock_blaster.serve(card, PORT)
        quiet(m.cmd_import, image=URL, audio=a.clip_a, name='WIFI A', index=None, gain=0.0, match=True)
        cimg = os.path.join(card, 'HD1_512.hda')
        with open(cimg, 'r+b') as f:            # the 360 "records" something: bitmap changes
            f.seek(3 * 512 + 100); b = f.read(1); f.seek(3 * 512 + 100); f.write(bytes([b[0] ^ 0xFF]))
        tampered = digest(cimg)
        res = mock.apply_pending()
        check(res.startswith('rejected') and 'sector 0x3' in res, f'patch rejected ({res})')
        check(digest(cimg) == tampered, 'nothing written when rejected')
        img = wifi360.RemoteImage(URL)
        check(not img.pending.overlay and 'rejected' in img.last_result, 'Replay360 sees the rejection and drops the stale changes')
        srv.shutdown(); srv.server_close()

        # ---------------------------------------------------------------- 3. power lost while applying
        print('3. power lost half way through applying')
        card, local = fresh(work, a.source)
        srv, mock = mock_blaster.serve(card, PORT)
        for img in (URL, local):
            quiet(m.cmd_import, image=img, audio=a.clip_a, name='WIFI A', index=None, gain=0.0, match=True)
        res1 = mock.apply_pending(fail_after_runs=2)
        res2 = mock.apply_pending()
        check(res2.startswith('applied'), f'next power-on completes it ({res1} -> {res2})')
        check(digest(os.path.join(card, 'HD1_512.hda')) == digest(local), 'card == local copy after recovery')
        srv.shutdown(); srv.server_close()

        # ---------------------------------------------------------------- 4. cancel + key
        print('4. cancel, and the transfer key')
        card, local = fresh(work, a.source)
        srv, mock = mock_blaster.serve(card, PORT, key='s3cret')
        wifi360.remember_device(f'127.0.0.1:{PORT}', 'wrong')
        ok, out = quiet(m.cmd_list, image=URL)
        check(not ok and '401' in out, 'wrong key refused')
        wifi360.remember_device(f'127.0.0.1:{PORT}', 's3cret')
        quiet(m.cmd_import, image=URL, audio=a.clip_a, name='WIFI A', index=None, gain=0.0, match=True)
        img = wifi360.RemoteImage(URL)
        img.cancel()
        check(mock.apply_pending() == 'no patch', 'cancelled patch is gone from the card')
        check(digest(os.path.join(card, 'HD1_512.hda')) == digest(local), 'card unchanged after cancel')
        srv.shutdown(); srv.server_close()
        wifi360.remember_device(f'127.0.0.1:{PORT}', '')
    finally:
        wifi360.Pending(f'127.0.0.1:{PORT}').clear()
        shutil.rmtree(work, ignore_errors=True)
        for f in set(os.listdir(m.UNDO_DIR)) - undo_before:
            os.remove(os.path.join(m.UNDO_DIR, f))
    print('\nALL PASSED' if not failures else f'\n{len(failures)} FAILED')
    sys.exit(1 if failures else 0)


if __name__ == '__main__':
    main()
