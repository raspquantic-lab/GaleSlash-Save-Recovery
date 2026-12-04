# Gale Slash Save Recovery 1.2.0

[**Download GaleSlash_Save_Recovery.exe for Windows x64**](https://github.com/raspquantic-lab/GaleSlash-Save-Recovery/releases/latest/download/GaleSlash_Save_Recovery.exe) · [v1.2.0 release notes](https://github.com/raspquantic-lab/GaleSlash-Save-Recovery/releases/tag/v1.2.0) · [SHA-256 checksum](https://github.com/raspquantic-lab/GaleSlash-Save-Recovery/releases/download/v1.2.0/SHA256SUMS.txt)

If you loaded a save with Gale Slash 2.2.5, scan it once. Updating to 2.2.6 alone can leave Damiane's fist in hidden equipment slot 21. If you first installed Gale Slash at 2.2.6 or later and never used a 2.2.5 save, you can skip this recovery.

Windows x64. Close Crimson Desert, run **GaleSlash_Save_Recovery.exe**, and click **Create Copies**. The program scans local manual saves and autosaves. It does not install a mod or replace a game save. You can run it after updating or removing the mod.

## Where the copies go

Open the Results.txt path shown by the application. A "Recovered copy" line gives the exact output directory under %LOCALAPPDATA%\GaleSlashRecovery\RecoveredCopies. Each result contains Original, Recovered and a receipt with SHA-256 checksums. Recovered holds save.save and the corresponding lobby.save if present. The game continues to use its existing slot. To try a recovered slot, close the game and copy the entire Recovered pair into a disposable copy of the corresponding slot. Keep the files together: when the tool issues a number, the recovered lobby contains its updated counter.

"Healthy" means the checked item and references already have a supported native state. No copy is created. "Existing copy" means the previously exported files were verified again. A failed slot has a specific reason in the log and the scan continues.

## How reconstruction works

Damiane's physical fist is Item_Fist_Damian, key 1003687. The supported Steam 3850 definitions use native equipment slot 13 and InvisibleInventory (14), which has five physical positions, 0 through 4. The tool prefers free position 0 and preserves items and reservations occupying other positions. An equipped native fist can remain equipped. The 2.2.5 legacy equipment slot is 21.

Each slot is processed on its own. The scanner reads its save.save and its companion lobby.save. It never imports items from another slot.

- When the physical fist is missing, construct a new ItemSaveData record for the recruited Damiane from the tested stock layout, including both item keys, one unit and five empty socket records. The new item's acquisition time uses the source file's last modification time. A stock fist in the bag can have no reservation. In that case no extra reservation is required.
- When an item number is missing or collides, issue a number above the same slot's LobbySaveData._generateNo counter and the recognized item and companion numbers. Skip candidate numbers already present in either decoded file. Change only the eight-byte counter field in the recovered lobby. Generating a number requires a readable lobby.save from that slot.
- When duplicate instances exist, keep the native-position record when available and remove attributable extras. Preserve existing stock attributes. Tagged fist reservations (including their nested item numbers) follow the surviving record. A legacy slot-21 selection is redirected to the native equipped weapon when identifiable.
- Preserve other physical items, companion gear and unrelated reservations. A full or entirely reserved native bag, unknown binary layouts or ambiguous ownership can prevent a safe repair. The tool reports the reason for that slot.

The native item constructor has been compared byte-for-byte with a fist saved by the game. The new number and repaired references have been verified in decoded and re-encoded save copies. In-game display and combat use after recovery into an alternate inventory position remain unverified. After creating a missing fist, in-game display, combat, weapon unequipping and subsequent in-game saves also remain unverified.

## Regression check

With the dependencies available, run `py -3.11 tests/reconstruction.py PATH_TO_COPIED_SLOT/save.save`. Use a copied Steam slot with a stock Damiane fist in inventory 14 position 0, no active fist reservation, and its original lobby.save beside it. The test constructs faults in memory and compares the recovered item, other items, counter and complete decoded stream against that stock slot.

## Build on Windows

Use the full Windows x64 CPython 3.11.6 installation and the .NET Framework 64-bit C# compiler in the standard Windows Framework64 directory.

```powershell
py -3.11 -m pip download --only-binary=:all: --no-deps --require-hashes -r requirements-build.txt -d downloads
py -3.11 build.py
py -3.11 verify_release.py .\reference\GaleSlash_Save_Recovery.exe .\dist\GaleSlash_Save_Recovery.exe
```

The output is dist/GaleSlash_Save_Recovery.exe. The last command compares a rebuild with a separate release reference supplied by the reviewer. The expected checksum is in SHA256SUMS.txt. The compiler timestamp and module version ID may vary. See DEPENDENCIES.md and the licenses directory. The program requires no administrator privileges and makes no network requests in the scan path.
