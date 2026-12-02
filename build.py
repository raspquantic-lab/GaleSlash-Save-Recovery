"""Build the English Nexus release using its original sources and pinned runtime inputs."""
import hashlib
import io
import json
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parent
PYTHON = Path(sys.base_prefix)
WHEEL = 'lz4-4.4.5-cp311-cp311-win_amd64.whl'
WHEEL_SHA256 = '8a842ead8ca7c0ee2f396ca5d878c4c40439a527ebad2b996b0444f0074ed004'
NATIVE_DLLS = {'_bz2.pyd', '_ctypes.pyd', '_hashlib.pyd', '_lzma.pyd', 'libcrypto-3.dll', 'libffi-8.dll'}


def checked(data, expected, label):
    actual = hashlib.sha256(data).hexdigest()
    if actual != expected:
        raise SystemExit(f'{label}: expected SHA-256 {expected}, found {actual}')
    return data


def add_entry(archive, name, data, timestamp, attributes):
    # The original archives used Windows ZIP metadata and zlib level 6.
    entry = ZipInfo(name, tuple(timestamp))
    entry.create_system = 0
    entry.external_attr = attributes
    archive.writestr(entry, data, compress_type=ZIP_DEFLATED, compresslevel=6)


def standard_library(spec):
    stream = io.BytesIO()
    with ZipFile(stream, 'w') as archive:
        for name in spec['files']:
            data = (PYTHON / 'Lib' / name).read_bytes()
            add_entry(archive, name, data, spec['time'], spec['attr'])
    return stream.getvalue()


def input_bytes(name, wheel, library):
    if name == 'runtime/python311.zip':
        return library
    if name.startswith('runtime/lz4/'):
        return wheel.read(name.removeprefix('runtime/'))
    if name.startswith('licenses/'):
        return (ROOT / name).read_bytes()
    if name.startswith('runtime/') and not name.endswith('._pth'):
        filename = Path(name).name
        directory = PYTHON / 'DLLs' if filename in NATIVE_DLLS else PYTHON
        return (directory / filename).read_bytes()
    return (ROOT / 'src' / name).read_bytes()


def main():
    if os.name != 'nt' or sys.version_info[:3] != (3, 11, 6) or struct.calcsize('P') != 8:
        raise SystemExit('Use the full Windows x86-64 distribution of CPython 3.11.6.')
    spec = json.loads((ROOT / 'release-inputs.json').read_text('utf8'))
    compiler = Path(os.environ['SystemRoot']) / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    form = ROOT / 'src/Recovery.cs'
    checked(form.read_bytes(), spec['form_sha256'], form.name)
    if not compiler.is_file():
        raise SystemExit(f'Missing .NET Framework C# compiler: {compiler}')
    wheel_path = ROOT / 'downloads' / WHEEL
    if not wheel_path.is_file():
        raise SystemExit(f'Missing downloads/{WHEEL}. See README.md.')
    wheel_bytes = checked(wheel_path.read_bytes(), WHEEL_SHA256, WHEEL)
    library = standard_library(spec['stdlib'])
    build_dir = ROOT / 'build'
    build_dir.mkdir(exist_ok=True)
    payload = build_dir / 'engine.zip'
    with ZipFile(io.BytesIO(wheel_bytes)) as wheel, ZipFile(payload, 'w') as archive:
        for entry in spec['entries']:
            name = entry['name']
            data = checked(input_bytes(name, wheel, library), entry['sha256'], name)
            add_entry(archive, name, data, entry['time'], entry['attr'])
    checked(payload.read_bytes(), spec['payload_sha256'], payload.name)
    # The English build was compiled under this assembly name, then renamed for upload.
    compiled = build_dir / 'GaleSlash_Save_Recovery_EN.exe'
    subprocess.run([str(compiler), '/nologo', '/codepage:65001', '/target:winexe', '/platform:x64',
                    '/r:System.Windows.Forms.dll', '/r:System.Drawing.dll', '/r:System.IO.Compression.dll',
                    f'/resource:{payload},engine.zip', f'/out:{compiled}', str(form)], check=True)
    output = ROOT / 'dist/GaleSlash_Save_Recovery.exe'
    output.parent.mkdir(exist_ok=True)
    shutil.copyfile(compiled, output)
    print(f'engine.zip SHA-256: {spec["payload_sha256"]}')
    print(f'{output.name} SHA-256: {hashlib.sha256(output.read_bytes()).hexdigest()}')
    print(f'Output: {output}')


if __name__ == '__main__':
    main()
