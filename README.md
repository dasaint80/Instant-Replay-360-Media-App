# Replay360

Add audio files to a **360 Systems Instant Replay** (DR-55x) as cuts, from a Windows PC.

The Instant Replay's SCSI drive is replaced by a [ZuluSCSI](https://zuluscsi.com/) whose SD card holds the
drive as an image file (`HD1_512.hda`). Replay360 reads and writes that image directly, so MP3/WAV/M4A/FLAC
clips can be loaded without recording them in real time on the unit.

![icon](build/replay360.ico)

## Features

- **Add audio files** as 48K Linear cuts (any format FFmpeg reads).
- **Match levels**: every new clip is brought to −23 LUFS with peaks held under −8 dBFS, the level that
  plays clean on the 360. Existing cuts can be re-leveled too.
- **Rename cuts** (15 characters) with a preview of what the 360's screen will show.
- **Replace** a cut's audio in place: it keeps its number, name and hot-keys.
- **Save a cut as WAV** (48K Linear cuts only; AC-2 is Dolby's codec and can't be decoded).
- **Undo**: every change saves the sectors it overwrites, so it can be reversed exactly (undo the newest first).
- **Back up** the whole card image in one click.

## Install

Download `Replay360-Setup-x.y.z.exe` from [Releases](../../releases) and run it. FFmpeg is included.
The installer is not code-signed, so Windows SmartScreen asks first: **More info → Run anyway**.

Working folders: `Documents\Replay360\clips`, `backups`, `undo`.

## Use

1. Power the Instant Replay **off**, take the SD card out and put it in a USB card reader
   (the ZuluSCSI's own USB mode reads at about 1 MB/s, too slow for a 3.2 GB image).
2. Start Replay360. It finds `HD1_512.hda` on the card (or use **Browse…**).
3. **Back up image** first.
4. Add, rename or level cuts.
5. Eject the card, put it back in the ZuluSCSI and power the 360 on.

## Command line

`import360.py` does everything the app does:

```
python import360.py list    G:\HD1_512.hda
python import360.py import  G:\HD1_512.hda song.mp3 [--name INTRO] [--index 5] [--gain -3] [--no-match]
python import360.py rename  G:\HD1_512.hda 1 "PRICE IS RIGHT"
python import360.py level   G:\HD1_512.hda [3 7 ...] [--lufs -23] [--peak -8]
python import360.py replace G:\HD1_512.hda 7 new.wav [--gain DB] [--no-match]
python import360.py extract G:\HD1_512.hda 1 out.wav
python import360.py undo    G:\HD1_512.hda undo\HD1_512.hda.undo-<time>.bin
```

Needs Python 3.12+ and FFmpeg (`winget install Gyan.FFmpeg`). The GUI is `Replay360.pyw`.

## Build the installer

```
build\build.bat
```

Needs Python 3.12 with `pip install pyinstaller`, FFmpeg from winget, and Inno Setup 6
(`winget install JRSoftware.InnoSetup`). Output: `build\installer\Replay360-Setup-<version>.exe`.
Bump `APP_VERSION` in `import360.py` and `AppVersion` in `build\Replay360.iss` for a new release.

## Tested with

- DR-552, firmware 2.035
- ZuluSCSI Blaster, firmware 2026.11.17, drive at SCSI ID 1 (`HD1_512.hda`, 3.2 GB; the 360 ignores space past ~3.2 GB)

How the disk format works is in [docs/disk-format.md](docs/disk-format.md). It was reverse-engineered,
so test on a copy of your image and keep backups.

## License

Replay360's own code is released under the [MIT License](LICENSE).

The installer bundles an unmodified **FFmpeg 9.1** Windows build (`9.1-full_build` from
[gyan.dev](https://www.gyan.dev/ffmpeg/builds/)), licensed under the **GPL v3**. Its license is installed
next to it as `FFmpeg-LICENSE.txt`. FFmpeg's source code is available from
[ffmpeg.org/download](https://ffmpeg.org/download.html) (release 9.1), and the build configuration from gyan.dev.
Replay360 runs `ffmpeg.exe` as a separate program and doesn't link to it.
