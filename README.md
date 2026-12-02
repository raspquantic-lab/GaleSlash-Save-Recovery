# Gale Slash Save Recovery 1.1.0

[**Download GaleSlash_Save_Recovery.exe for Windows x64 (latest release)**](https://github.com/raspquantic-lab/GaleSlash-Save-Recovery/releases/latest/download/GaleSlash_Save_Recovery.exe) · [v1.1.0 release notes and files](https://github.com/raspquantic-lab/GaleSlash-Save-Recovery/releases/tag/v1.1.0) · [v1.1.0 SHA-256 checksum](https://github.com/raspquantic-lab/GaleSlash-Save-Recovery/releases/download/v1.1.0/SHA256SUMS.txt)

If your Crimson Desert saves were used with **Gale Slash 2.2.5**, run the scanner once with the game closed. That release could leave Damiane's existing fist in hidden equipment slot 21. Updating to 2.2.6 can leave the saved item there. Users who started with 2.2.6 and never used a 2.2.5 save can skip recovery.

## Scan and Repair

1. Close Crimson Desert. Open the EXE under the Windows account that owns the saves.
2. Click **Scan and Repair**. The tool scans manual saves and autosaves across account folders under the recognized CD, CD_Epic and CD_GamePass save paths in Local AppData. The verified format is the Steam SAVE v2 layout used with game build 3850.
3. Read the summary and open the displayed Results.txt path for individual outcomes. Recovered means a verified file was installed. Healthy means the tool found one identifiable physical Damiane fist in a supported stock location with consistent checked references. Failed includes the reason. A failure in one slot does not stop the scan. These labels describe saved data. The application cannot see the in-game inventory screen.
4. Continue playing from the slot you recovered. No character switch, game re-save, mod installation or DMM mount is required to run the tool.

## What the scanner checks and changes

The scanner finds Damiane's item (key 1003687) across the serialized inventories, player equipment, companion equipment and companion personal inventories. It distinguishes ownership from cached reservation copies. It checks the item's unique number, stack count, location and overlapping positions. A single native equipped fist on companion 4 in slot 13 can also pass the check.

When returning an existing instance, it uses inventory key 14 (InvisibleInventory). The checked stock table defines five positions. Position 0 is preferred when available. If occupied, the scanner selects a free, unreserved position in the stock range 0–4 and leaves the occupant in place. It also supports misplaced inventory records, the hidden slot in the separate player equipment list, and certain stale item-specific inventory routes and equipment reservations. It can update a known obsolete selection if the corresponding native weapon exists. It preserves the physical fist's original unique number and attributes. It does not manufacture an item or allocate new IDs. Missing or ambiguous ownership, conflicting identities, a full destination or an unsupported serialized layout produce a reason in the log.

The verification compares the full physical inventory and equipment records, accounting for relocated object pointers and the target's position. This covers other items' numbers, attributes, enhancements, sockets and dyes in those records. A second scan checks that the candidate needs no further changes. The candidate is encoded, authenticated, reopened, and compared with the verified data before replacement.

## Validation of alternate inventory positions

All eight occupancy patterns for positions 0, 1 and 2 were tested on save copies containing a readable item list. For example, existing items at 0 and 2 stayed in place while the fist returned to 1. If another item reserved 1, the tool used 3. Filling positions 0 through 3 sent the fist to 4. When all five positions were occupied the file stayed unchanged.

The tests verified the encoded saves, the original fist ID, other item records and equipment reservations. The tool also requires the native inventory item list to be present and ordered by position. A completely empty container with an omitted list, or a list with out-of-order records, is reported as Failed and left untouched. **In-game display and combat use of Damiane's fist after recovery to an alternate inventory position have not yet been verified.**

## Original files and backups

The program creates a separate run directory under `%LOCALAPPDATA%\GaleSlashRecovery\Runs`. In Backups it writes and reads back the original save.save, any lobby.save, and a receipt containing hashes, the item number, the number of verified records and the old and new locations. The live lobby.save is left alone. A healthy slot is read only. The program rechecks for the game and changes to the slot, uses Windows ReplaceFileW and compares both the installed and displaced files. It attempts rollback if those checks fail. A failed or interrupted operation can leave diagnostic files in the backup. Backup and log paths are local to your user account.

The application runs under the current account, does not request administrator privileges, and makes no network requests in its recovery path. It extracts a bundled Python runtime to a temporary directory and starts it locally. It checks whether the game is running. The game, mod manager and shared loader are not needed.

## Build from source

Use full 64-bit CPython **3.11.6** for Windows and the .NET Framework C# compiler under `%SystemRoot%\Microsoft.NET\Framework64\v4.0.30319\csc.exe`. See [dependency versions and licenses](DEPENDENCIES.md). Windows PowerShell commands from the extracted source root:

```powershell
py -3.11 -c "import sys, struct; print(sys.version, struct.calcsize('P') * 8)"
py -3.11 -m pip download --only-binary=:all: --no-deps --require-hashes -r requirements-build.txt -d downloads
py -3.11 build.py
```

The build reads the pinned wheel without installing it and verifies the sources and embedded payload against release-inputs.json. An offline build can use a previously downloaded and hash-checked wheel. The resulting program is **dist/GaleSlash_Save_Recovery.exe**. For comparison with the distributed binary:

```powershell
py -3.11 verify_release.py .\reference\GaleSlash_Save_Recovery.exe .\dist\GaleSlash_Save_Recovery.exe
```

The .NET Framework compiler generates a build timestamp and module version ID. The comparison checks all other bytes. The distributed file's whole-file hash appears in SHA256SUMS.txt.

## Replay the occupied-position regression

For developers with a disposable eligible Steam save, install the pinned LZ4 wheel in the test interpreter and run `py -3.11 tests/replay.py path-to-a-copied-save.save`. This optional regression uses an input with the existing fist in the obsolete slot, a free position 0 and another item in storage 14. It constructs the occupied case in memory, compares full item records, checks duplicate detection and reopens a repaired container. It only reads the supplied file. No game saves are distributed.
