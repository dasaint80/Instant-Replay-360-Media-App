# Instant Replay disk format (DR-55x, firmware 2.035)

Reverse-engineered by comparing disk images before and after recording, deleting and naming cuts on the unit.
Everything is big-endian. A sector is 512 bytes.

## Layout

| Where | What |
|---|---|
| sector 0 | Superblock. Bytes 0–2 hold the sector count the 360 uses (`0x5FDA80` = 6,281,856 sectors ≈ 3.2 GB, the maximum). The volume name is "UNTITLED". |
| sectors 1–24 | Allocation bitmap: 1 bit per 64-sector (32 KB) unit, MSB first. **This is the authority for free space.** |
| 0x19 / 0x1A | Root directory header / data |
| 0x400 / 0x401 | Directory "0" header / data: the cuts |
| 0x480 | `$$TRASH$$` free-extent list. It doesn't exist on a freshly formatted disk and isn't reliable; use the bitmap. |
| ≥ 0x80000 | Cut files. The 360 never puts cuts below this sector. |

Root directory entries: `.Code`, `.AB`, `.Bank` (hot-keys), `.Presets`, `.Events`, `.setup` (checksummed),
`.useCode`, and directory `0`.

### Strings

Text is ASCII with the **high bit set on the last character** ("UNTITLED" ends in `0xC4`).

### Directory entries (32 bytes)

| Bytes | Field |
|---|---|
| 0–27 | Name, last character has the high bit set; first byte `00` = deleted. Cuts are named by number: `"001"`. |
| 28–31 | Sector of the file header |

Directory "0" starts with `..`, `.` and `DSC_DEFRAG`, then the cuts.

### File header (1 sector)

| Bytes | Field |
|---|---|
| 0 | Type: `03` file, `BF` directory |
| 9–12 | Size in bytes |
| 16… | Extents: 3-byte start sector + 2-byte length in sectors, repeated, ending with zeros |

## Cuts

A cut file at sector `H`:

| Sector | Contents |
|---|---|
| H | File header. The size counts 0x400 + the audio bytes. |
| H+1, H+2 | CART header (0x400 bytes), below |
| H+3… | Audio |

Cuts are allocated in whole 64-sector units, aligned to 0x10000 bytes.

### CART header (offsets from H+1)

| Offset | Field |
|---|---|
| 0x00 | `"CART"`, `"2.10"` |
| 0x20, 0x28 | Audio length in bytes (twice) |
| `"VERSION  2.035"` | Firmware that wrote it |
| 0x176 | Duration in 512-sample blocks, minus 1 |
| 0x17A–0x17D | Format bytes. The high bit of 0x17D set means Linear; AC-2 has `03 D2 … 00 01`. |
| 0x182–0x190 | **Name**, 15 characters. The 360 pads with spaces or NULs. This is the only copy of the name on the disk. |

### Audio formats

- **48K Linear**: raw signed 16-bit big-endian PCM, stereo interleaved, 48 kHz. Replay360 writes this format.
- **44.1K Linear**: same at 44.1 kHz.
- **AC-2** (the unit's default): Dolby AC-2. Frames are 192 bytes per 256 samples, 288 kbps, with a 42-byte
  side-info header in L/R pairs. No open decoder or encoder exists, so AC-2 cuts can't be imported or extracted.

## Adding a cut (what import360.py does)

1. Find a run of free units in the bitmap at or above 0x80000.
2. Write the audio at H+3, padded to whole 512-sample blocks.
3. Write the CART header (from a template recorded by the 360) with lengths, duration and name.
4. Write the file header with extents covering H+1 to the end of the allocation.
5. Mark the units used in the bitmap, and carve them out of `$$TRASH$$` if it exists.
6. Add a `"NNN"` entry to directory "0" and grow its size.

The 360 rewrites `.Bank` and `.setup` itself on its next boot. That's expected.

## Things learned the hard way

- Undo files must be applied newest-first.
- Don't put undo files or extra `HD*` files on the SD card: ZuluSCSI scans the card for `HD*` images.
- Cuts peaking near 0 dBFS sound distorted on the 360's output even though the data isn't clipped;
  −23 LUFS with peaks under −8 dBFS plays clean.
