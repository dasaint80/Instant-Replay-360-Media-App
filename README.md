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
- **Wi-Fi transfers** (new in 1.2.0): with the [Replay360 Wi-Fi firmware](#wi-fi-no-cables-at-all) on a
  ZuluSCSI Blaster, send cuts to the 360 over your network while it's running. They're applied at the next power-cycle.

## Install

Download `Replay360-Setup-x.y.z.exe` from [Releases](../../releases) and run it. FFmpeg is included.
The installer is not code-signed, so Windows SmartScreen asks first: **More info → Run anyway**.

Working folders: `Documents\Replay360\clips`, `backups`, `undo`.

## Use

You can reach the card in three ways: Wi-Fi (below), USB, or a card reader.

- **Over the ZuluSCSI's USB-C port (no need to pull the card).** Put `EnableUSBMassStorage=1` in the
  `[SCSI]` section of `zuluscsi.ini`. Route a USB-C extension cable from the Blaster to the outside of the
  unit once. Then, with the 360 **powered off**, plug the cable into the PC: the ZuluSCSI powers up from USB
  and the card shows up as a drive. This link is slow (about 1 MB/s), but Replay360 only writes what
  changes, and **Back up image** copies only the used parts of the disk. A full card of clips takes minutes, not an hour.
- **SD card in a USB card reader.** This is faster, but the card has to come out of the unit.

Then:

1. Start Replay360. It finds `HD1_512.hda` by itself (or use **Browse…**).
2. **Back up image** first.
3. Add, rename or level cuts.
4. Click **Eject card**.
5. **Unplug the USB cable before powering the 360 on.** If a computer is connected when the ZuluSCSI
   boots, it starts as a USB drive and the 360 won't see its disk.

**Restore backup…** puts the card back exactly as it was in a backup. It saves a backup of the card as it is now first.

## Wi-Fi: no cables at all

A ZuluSCSI Blaster with the optional **RM2 Wi-Fi module** can take clips over Wi-Fi while the 360 is running.
That needs the **Replay360 Wi-Fi firmware**: the official ZuluSCSI firmware plus a small transfer server
([source](https://github.com/dasaint80/ZuluSCSI-firmware/tree/replay360-wifi),
[download](https://github.com/dasaint80/ZuluSCSI-firmware/releases), GPL v3).

**Install it once** (over USB or a card reader):
1. Copy `ZuluSCSI_Blaster_Replay360_*.bin` to the root of the SD card.
2. Add your Wi-Fi to `zuluscsi.ini`. Use a 2.4 GHz network:
   ```ini
   [SCSI]
   WiFiSSID = "your network"
   WiFiPassword = "your password"

   [WiFiTransfer]
   Enable = 1
   Image = HD1_512.hda
   TransferKey = "a long random string"
   ```
3. Power the 360 on. The Blaster updates itself and joins the network as **`replay360.local`**.

**Then, every time:**
1. With the 360 **on**, click **Wi-Fi…** in Replay360, enter `replay360.local` and the transfer key, and click **Connect**.
2. Add, rename or level cuts as usual. The status line shows **CHANGES WAITING**.
3. **Power-cycle the 360.** Leave it off for about 10 seconds, so the Blaster restarts too. The changes are written
   before the 360 reads its disk, and the status line shows the result.

The 360 keeps its own copy of the disk's file system in memory, which is why changes wait for a power-cycle.
If you record or edit on the 360 after sending changes, the Blaster refuses them and writes nothing.
Replay360 tells you, and you send them again. How it works: [docs/wifi-transfer.md](docs/wifi-transfer.md).

To remove the Wi-Fi firmware, copy any official `ZuluSCSI_Blaster_*.bin` to the card and power-cycle.

## Command line

`import360.py` does everything the app does. Anywhere an image path goes, `wifi://replay360.local` works too:

```
python import360.py list    G:\HD1_512.hda
python import360.py import  G:\HD1_512.hda song.mp3 [--name INTRO] [--index 5] [--gain -3] [--no-match]
python import360.py rename  G:\HD1_512.hda 1 "PRICE IS RIGHT"
python import360.py level   G:\HD1_512.hda [3 7 ...] [--lufs -23] [--peak -8]
python import360.py replace G:\HD1_512.hda 7 new.wav [--gain DB] [--no-match]
python import360.py extract G:\HD1_512.hda 1 out.wav
python import360.py undo    G:\HD1_512.hda undo\HD1_512.hda.undo-<time>.bin
python import360.py backup  G:\HD1_512.hda D:\backups\today          # used areas only
python import360.py restore G:\HD1_512.hda D:\backups\today\HD1_512.hda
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
