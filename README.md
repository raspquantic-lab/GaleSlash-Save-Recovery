# Gale Slash Save Recovery

[**Download GaleSlash_Save_Recovery.exe for Windows x64**](https://github.com/raspquantic-lab/GaleSlash-Save-Recovery/releases/latest/download/GaleSlash_Save_Recovery.exe) · [Release notes and checksum](https://github.com/raspquantic-lab/GaleSlash-Save-Recovery/releases/latest)

**If you previously installed Gale Slash 2.2.5, run this utility once with Crimson Desert closed.** Version 2.2.5 could leave Damiane's unarmed item in hidden equipment slot 21. Updating the mod to 2.2.6 alone leaves that record in existing saves. The utility scans your saves and repairs those with the known condition.

**If 2.2.6 or later was your first Gale Slash version and your saves never used 2.2.5, you can skip recovery.**

| Release v1.0.0 for Windows x64 | Value |
| --- | --- |
| Size | 7,499,776 bytes |
| SHA-256 | `945ee886a1c177c88d6e314b912c1d8cfcd27b91f988b9253434c01e71c22fa6` |
| Embedded recovery archive SHA-256 | `625b82b8020fb700c9b26cf4a513bb56c211da70611aa0fda758d7646ca69f00` |

## Use the program

1. Download the EXE using the link above. Close Crimson Desert and run it under the Windows account that owns the saves. A standard user account is sufficient. The program includes its own Python runtime.
2. Click **Scan and Repair**. The program looks under `%LOCALAPPDATA%\Pearl Abyss\{CD,CD_Epic,CD_GamePass}\save\<account>\slot<number>` for manual saves and autosaves. The tested format is the Steam SAVE v2 layout used by build 3850. Detecting another storefront's folder does not establish compatibility with that storefront's save format.
3. Read the totals. **Recovered** means the tool replaced and checked the file. **Healthy** means the scan found no repair to apply. **Failed** means the tool could not complete that slot. It continues with the remaining slots and reports folder discovery errors separately.
4. The result window gives the path to `Results.txt` and, when created, the backup directory. Both are under `%LOCALAPPDATA%\GaleSlashRecovery\Runs\<run>\`. Logs and receipts can contain local account IDs and file paths.

The program runs locally. Its recovery path makes no network requests, and it requires neither DMM nor a mod installation.

## What changes in a save

The scanner recognizes the SAVE header, checks container size and version, decodes the compressed and encrypted data, and parses the inventory and companion records. It checks for companion 4 (Damiane), item key 1003687, slot 21, and an available position 0 in native inventory 14. It rejects ambiguous placements, duplicate items, an occupied destination and unsupported layouts. A supported layout without Damiane can pass through unchanged.

For an affected save it moves the existing item record into inventory 14, position 0. It adjusts the slot field, list counts, block sizes, offsets and relocatable references. If Damiane's last-selected weapon still names the old slot, it restores the native selection only after checking that the native weapon slot is occupied. The program recompresses the save and writes a fresh nonce and integrity tag. It reopens the result in memory and compares the inventory, player equipment and companion equipment records, including the moved item's unique number.

Before replacing `save.save`, the program creates and reads back a backup of the original, copies `lobby.save` if present and writes a receipt with the old and new SHA-256, item number and verified record count. It rechecks the slot, uses Windows `ReplaceFileW`, then checks the displaced and installed bytes. Recognized healthy saves are read only. A failed or interrupted run can leave diagnostic files in the backup folder. See the [security review](SECURITY-REVIEW.md) for limits and other filesystem access.

## Source and build instructions

The [application source](src) includes the Windows interface and the nine modules used by the recovery engine. The [dependency inventory](DEPENDENCIES.md) identifies the upstream libraries and licenses.

Use Windows x64, the **full 64-bit CPython 3.11.6 installation** with its standard library and Python launcher, and the .NET Framework 4.8.1 C# compiler. The public build uses the Windows Framework compiler under `%SystemRoot%\Microsoft.NET\Framework64\v4.0.30319\csc.exe`. The release's interpreter binaries come from the full Windows installation. [Python 3.11.6 installer](https://www.python.org/downloads/release/python-3116/) · [.NET Framework 4.8.1](https://dotnet.microsoft.com/en-us/download/dotnet-framework/net481)

Run these commands from the extracted repository root in PowerShell. First check which Python installation the launcher selected.

```powershell
py -3.11 -c "import sys, struct; print(sys.version, struct.calcsize('P') * 8)"
```

The output must identify **3.11.6** and **64** bits. If the launcher selects a different 3.11 release, use the full path to the correct `python.exe` wherever these instructions use `py -3.11`.

Download the x64 LZ4 wheel into the project. The build reads it directly, so it does not need to be installed into Python.

```powershell
New-Item -ItemType Directory -Force downloads | Out-Null
$wheel = 'lz4-4.4.5-cp311-cp311-win_amd64.whl'
$url = 'https://files.pythonhosted.org/packages/18/47/715865a6c7071f417bef9b57c8644f29cb7a55b77742bd5d93a609274e7e/'
Invoke-WebRequest -Uri ($url + $wheel) -OutFile (Join-Path downloads $wheel)
py -3.11 build.py
```

The wheel may also be staged offline or obtained with `py -3.11 -m pip download --only-binary=:all: --no-deps --require-hashes -r requirements-build.txt -d downloads`. The build checks the entire wheel and each embedded input against the release hashes before compiling. Only dependency acquisition uses the network.

The resulting executable is **`dist\GaleSlash_Save_Recovery.exe`**. The intermediate assembly is named `GaleSlash_Save_Recovery_EN.exe`, as it was before the uploaded file was renamed. The repository contains the actual English form and the nine Python modules from the release. The public build script uses relative paths and rebuilds the release payload from those files, the pinned wheel and CPython.

## Verify the result

The legacy C# compiler generates a timestamp and a new .NET module version ID for each build. Use `SHA256SUMS.txt` to identify the submitted file. If you have that file, run this read-only comparison against your rebuild.

```powershell
Get-FileHash -Algorithm SHA256 .\submitted\GaleSlash_Save_Recovery.exe
py -3.11 verify_release.py .\submitted\GaleSlash_Save_Recovery.exe .\dist\GaleSlash_Save_Recovery.exe
```

Here `submitted` is an example folder for the original Nexus file. The verifier authenticates the reference hash and compares **every byte** outside the two compiler-generated fields. The clean rebuild on the recorded toolchain passed this comparison. Other compiler versions may generate different output. The [dependency inventory](DEPENDENCIES.md) lists the toolchain, component versions and upstream sources.
