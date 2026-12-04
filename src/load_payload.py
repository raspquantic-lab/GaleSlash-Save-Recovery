"""Prepare the save bytes for a Steam 3850 load. No file reads or writes."""
from struct import unpack_from

import migrate
import save_crypto
from reconstruct import recover


def restore_loaded_parc(raw, verify_change=None):
    """Reconstruct a standalone copy using evidence available in that stream."""
    layout = migrate.Layout.read(raw)
    fixed, changes = recover(layout)
    if changes and verify_change is not None:
        verify_change(layout, fixed)
    return fixed.raw if changes else raw


def for_load(content, verify_change=None):
    """Return the original object for a clean save, or a verified replacement."""
    decoded = decode(content)
    raw = bytes(decoded.decompressed_blob)
    fixed = restore_loaded_parc(raw, verify_change)
    if fixed is raw:
        return content
    payload = migrate.encode(decoded, fixed)
    verified = decode(payload)
    migrate.require(verified.decompressed_blob == fixed, 'Save validation failed')
    return payload


def decode(content):
    limit = 512 * 1024 * 1024
    header = save_crypto.HEADER_SIZE
    migrate.require(header <= len(content) <= limit and content[:4] == b'SAVE',
                    'Unsupported save container')
    version = unpack_from('<HH', content, save_crypto.VERSION_OFFSET)
    raw_size, packed_size = unpack_from('<II', content, save_crypto.UNCOMP_SIZE_OFFSET)
    migrate.require(version == (2, 0x80) and 0 < raw_size <= limit and
                    packed_size == len(content) - header, 'Unsupported container size or version')
    return save_crypto.load_save_bytes(content)
