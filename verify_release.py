"""Compare a local copy of the reference EXE and a rebuild without running either."""
import argparse
import hashlib
from pathlib import Path
import struct

SUBMITTED = 'b7273441d11ab40bec85a6bf3c66293d1c201b9cdf17df158440404647a7b101'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('submission', type=Path)
    parser.add_argument('rebuild', type=Path)
    args = parser.parse_args()
    original = args.submission.read_bytes()
    candidate = args.rebuild.read_bytes()
    if hashlib.sha256(original).hexdigest() != SUBMITTED:
        raise SystemExit('The reference file does not match the SHA-256 for this v1.1.0 executable.')
    if len(candidate) != len(original):
        raise SystemExit('The EXE sizes differ.')

    # Derive these offsets only from the authenticated reference layout for this release.
    pe = struct.unpack_from('<I', original, 0x3c)[0]
    metadata = original.index(b'BSJB')
    guid_header = original.index(b'#GUID\0', metadata)
    guid_offset, guid_length = struct.unpack_from('<II', original, guid_header - 8)
    guid = metadata + guid_offset
    if original[pe:pe+4] != b'PE\0\0' or guid_length != 16:
        raise SystemExit('Unexpected reference PE or .NET GUID heap.')
    timestamp = pe + 8
    # One GUID in the heap: the module version ID (MVID). Compare every other byte.
    for start, end in ((0, timestamp), (timestamp + 4, guid), (guid + 16, len(original))):
        if original[start:end] != candidate[start:end]:
            raise SystemExit('Mismatch outside the COFF timestamp or the .NET module version ID.')
    print('PASS: every byte matches outside the COFF timestamp and .NET module version ID.')
    print(f'Reference SHA-256: {SUBMITTED}')
    print(f'Rebuilt SHA-256:   {hashlib.sha256(candidate).hexdigest()}')


if __name__ == '__main__':
    main()
