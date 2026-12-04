# Wi-Fi transfers (design)

Firmware source: [dasaint80/ZuluSCSI-firmware, branch `replay360-wifi`](https://github.com/dasaint80/ZuluSCSI-firmware/tree/replay360-wifi)
(`src/ZuluSCSI_r360.cpp`). PC side: `wifi360.py`. `tests/mock_blaster.py` follows the same rules for testing
without hardware.

Tested on a DR-552 (firmware 2.035) with a ZuluSCSI Blaster Rev 2026 and RM2:
- Listing over Wi-Fi: 1.7 s.
- Reads: 1.1 MB/s.
- A clip applied at power-on in 150 ms.
- A pending change rejected after the 360 deleted a cut.

Goal: send clips to the Instant Replay without touching the SD card or the USB cable, using the
RM2 Wi-Fi module on the ZuluSCSI Blaster.

## The problem to design around

The 360 keeps its own copy of the disk's file system (directory, allocation bitmap) in memory while it
runs. If anything changes the disk image behind its back, its next write can overwrite our change, or
ours can corrupt its view. So **nothing may change the image while the 360 is using it.**

## The solution: stage now, apply at power-on

```
Replay360 (PC)                         ZuluSCSI Blaster (firmware)
--------------                         ---------------------------
read disk structures   ── HTTP GET ──▶  reads sectors of HD1_512.hda (read-only, safe while the 360 runs)
plan the change locally
  (same code as USB/card reader)
upload a patch file    ── HTTP PUT ──▶  saves it as R360PTCH.BIN on the SD card (a separate file;
                                        the disk image is not touched)
                                        ...
"Power-cycle the 360"                   next power-on, BEFORE the disk is presented to SCSI:
                                          check the patch, apply it to the image, log the result
                       ◀── HTTP GET ──  report: applied / rejected (and why)
```

The firmware has no knowledge of the 360's disk format. All of that stays in Replay360. The firmware only
reads sectors, stores a patch, and applies it.

## Patch file (R360PTCH.BIN)

All integers big-endian.

| Field | Size |
|---|---|
| magic `R360PAT1` | 8 |
| image file name, NUL-padded | 32 |
| image size in bytes | 8 |
| number of *expect* entries `E` | 4 |
| number of *write* runs `W` | 4 |
| `E` × expect: sector (4) + CRC-32 of the 512 bytes the PC saw (4) | 8·E |
| `W` × write run: first sector (4) + sector count (4) + data (count·512) | … |
| CRC-32 of everything above | 4 |

**Expect** entries are every sector Replay360 read while planning (the directory, bitmap, headers, and any
audio it re-levels). If the 360 changed any of them since (for example, a cut was recorded), the patch is
**rejected**, and nothing is written.

**Writes** are applied in file order: audio first, then cut headers, then the bitmap and directory last.

### Power loss during apply

The patch file is deleted only after every write is done and synced. On the next boot, an expect sector
is accepted if it matches either the *old* contents or the *new* contents from the patch. So a
half-applied patch is detected and completed, not rejected.

## Firmware HTTP API (port 80)

Every request carries `X-R360-Key: <key>` when `TransferKey` is set in `zuluscsi.ini`.

| Request | Answer |
|---|---|
| `GET /r360/info` | JSON: firmware version, image name and size, pending patch, result of the last apply |
| `GET /r360/read?s=<sector>&n=<count>` | raw sectors, count ≤ 128 (64 KB) |
| `PUT /r360/patch` (body = patch file) | stored as `R360PTCH.TMP`, renamed to `R360PTCH.BIN` once complete and its CRC checks out |
| `DELETE /r360/patch` | cancel a pending patch |

## zuluscsi.ini

```ini
[SCSI]
WiFiSSID = "your network"
WiFiPassword = "your password"

[WiFiTransfer]
Enable = 1
Image = HD1_512.hda
TransferKey = "something only you know"
```

The Blaster's IP address is logged to `zululog.txt`. Use a DHCP reservation on the router so it doesn't change.

## Using it

1. In Replay360, pick **Wi-Fi** and enter the Blaster's address (and key, if set).
2. Add, rename or level cuts as usual. Each change is uploaded as a patch.
3. **Power-cycle the 360.** The patch is applied before the 360 sees the disk.
4. Replay360 shows "applied" (or "rejected: the disk changed on the 360, nothing was written").
