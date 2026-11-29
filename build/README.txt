Replay360 - cut importer for the 360 Systems Instant Replay (DR-55x) on a ZuluSCSI card
=====================================================================================

What it does
  Adds audio files (MP3, WAV, M4A, FLAC, ...) to the Instant Replay's disk image
  (HD1_512.hda on the ZuluSCSI SD card) as 48K Linear cuts, and lets you rename cuts,
  match their levels, replace a cut's audio, save a cut as WAV, and undo changes.

Before you start
  1. Power the Instant Replay OFF, take the SD card out, and put it in a USB card reader.
     (Don't use the ZuluSCSI's own USB port - it is far too slow.)
  2. Start Replay360. It finds HD1_512.hda on the card by itself (or use Browse...).
  3. Click "Back up image" first. Backups go to Documents\Replay360\backups.
  4. When done, eject the card, put it back in the ZuluSCSI, and power the 360 on.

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
