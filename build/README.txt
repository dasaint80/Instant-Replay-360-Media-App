Replay360 - cut importer for the 360 Systems Instant Replay (DR-55x) on a ZuluSCSI card
=====================================================================================

What it does
  Adds audio files (MP3, WAV, M4A, FLAC, ...) to the Instant Replay's disk image
  (HD1_512.hda on the ZuluSCSI SD card) as 48K Linear cuts, and lets you rename cuts,
  match their levels, replace a cut's audio, save a cut as WAV, and undo changes.

Before you start
  1. Power the Instant Replay OFF. Then EITHER plug the ZuluSCSI's USB-C cable into this PC
     (needs EnableUSBMassStorage=1 in zuluscsi.ini) OR put the SD card in a USB card reader.
  2. Start Replay360. It finds HD1_512.hda by itself (or use Browse...).
  3. Click "Back up image" first. Backups go to Documents\Replay360\backups.
     Only the used parts are copied, so it takes a couple of minutes even over the slow ZuluSCSI USB.
  4. When done, click "Eject card".
  5. UNPLUG THE USB CABLE BEFORE POWERING THE 360 ON - with a computer connected the ZuluSCSI
     starts as a USB drive and the 360 will not see its disk. (Or put the SD card back.)

Wi-Fi (Blaster with RM2 Wi-Fi module + the Replay360 Wi-Fi firmware)
  Firmware and setup: https://github.com/dasaint80/ZuluSCSI-firmware/releases
  With the 360 ON: click "Wi-Fi...", enter replay360.local and your transfer key, Connect.
  Add / rename / level cuts as usual - the status line shows CHANGES WAITING.
  Then power-cycle the 360 (off ~10 seconds): the changes are written before the 360 reads its disk.
  If you record or edit on the 360 in between, the changes are refused (nothing written) - send again.

Folders (created in Documents\Replay360)
  clips     put audio you want to add here ("Open clips folder" button)
  backups   full copies of the card image
  undo      one undo file per change; undo the newest first

Notes
  - New audio is matched to -23 LUFS with peaks kept under -8 dBFS ("Match level"),
    the level that sounds right on the 360. Untick it to import at the original level.
  - Names are up to 15 characters, capital letters, digits, space _ - .
  - Only cuts recorded as 48K Linear can be replaced or saved as WAV
    (AC-2 cuts recorded on the 360 are compressed with a codec nothing else can read).

Replay360 includes an unmodified FFmpeg 9.1 build (ffmpeg.exe, from https://www.gyan.dev/ffmpeg/builds/),
licensed under the GPL v3; see FFmpeg-LICENSE.txt. FFmpeg source code: https://ffmpeg.org/download.html
