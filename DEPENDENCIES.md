# Build and dependency inventory

## Reference environment

| Component | Version or setting |
| --- | --- |
| OS used for the comparison build | Windows 11 x64 25H2, build 26200.9974 |
| Build Python and embedded runtime | Full Windows x86-64 CPython 3.11.6, MSC v.1935 |
| ZIP writer | Python 3.11.6 `zipfile`, zlib 1.2.13, DEFLATE level 6 |
| C# compiler | Windows .NET Framework 64-bit `csc.exe`, file version 4.8.9221.0 |
| Installed .NET Framework | 4.8.1, registry release 533509 |
| C# options | Windows GUI executable, x64, UTF-8 source, embedded resource `engine.zip` |
| Explicit framework references | `System.Windows.Forms.dll`, `System.Drawing.dll`, `System.IO.Compression.dll` |
| Python wheel | `lz4-4.4.5-cp311-cp311-win_amd64.whl`, 99,491 bytes |
| Wheel SHA-256 | `8a842ead8ca7c0ee2f396ca5d878c4c40439a527ebad2b996b0444f0074ed004` |

The compiler command is in [build.py](build.py). Python and the wheel are external build inputs. The build checks the release inventory before invoking the compiler. [CPython release](https://www.python.org/downloads/release/python-3116/) · [Python LZ4 wheel and hashes](https://pypi.org/project/lz4/4.4.5/#files)

## Files in the shipped program

| Component | Origin and role |
| --- | --- |
| `Recovery.cs` | English Windows Forms entry point compiled into this assembly. |
| `scan.py`, `native_io.py` | Local save discovery, process-name check, verified copy export and reporting. The public tree includes the English application sources. |
| `load_payload.py`, `reconstruct.py`, `compat226.py`, `migrate.py`, `verify227_records.py` | Save-format checks, item relocation and verification of inventory and equipment records. |
| `stock_fist.py` | Constructs the supported native fist record and advances the slot lobby counter when issuing an item number. |
| `save_parser.py`, `models.py`, `save_crypto.py` | Adapted from RicePaddySoftware's Crimson Desert save editor, MPL-2.0. The parser recognizes an explicit empty inventory list ending at the enclosing size trailer. The models match upstream. The crypto module exposes `load_save_bytes` for in-memory verification. See [upstream source at the pinned revision](https://github.com/NattKh/CRIMSON-DESERT-SAVE-EDITOR-AND-GAME-MODS/tree/96e7f78fcb00d6cb5615171a7f359f0c2de5b114/CrimsonSaveEditor) and the [included license](licenses/RicePaddySoftware-MPL-2.0.txt). |
| Python runtime | CPython executable and DLLs, isolated path configuration and 638 standard-library source files in `python311.zip`. Native components include `_ctypes`, libffi, `_hashlib`, OpenSSL libcrypto 3.0.11, `_bz2`, `_lzma`, and Microsoft VC runtime DLLs 14.34.31938.0, as supplied with CPython. [Included CPython and component notices](licenses/Python-3.11.txt) |
| LZ4 | Five Python/native extension files from the pinned wheel. The bundled extension reports liblz4 1.9.4. The save format uses block compression. [Wheel source](https://github.com/python-lz4/python-lz4/tree/v4.4.5) · [Included license](licenses/python-lz4.txt) |

The [release inventory](release-inputs.json) specifies the SHA-256 and original ZIP metadata of all entries in `engine.zip`, the form source hash and the ordered standard-library file list. The upstream Python installer supplies the native components. The repository contains the actual repair and UI sources, the three license files embedded in the application and the instructions needed to reconstruct its bundled runtime.
