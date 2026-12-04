"""Repair the documented Gale Slash slot-21 signature in a copied Steam save."""

import argparse
from dataclasses import dataclass
import os
from pathlib import Path
import re
import struct
import sys
from tempfile import NamedTemporaryFile

import lz4.block
import save_crypto
from save_parser import decode_object_blocks, parse_schema, parse_toc

DAMIANE = 4
FIST_ITEM = 1003687
FIST_INVENTORY = 14
FIST_INVENTORY_CAPACITY = 5  # Steam 3850 InvisibleInventory default and maximum
NATIVE_WEAPON_SLOT = 13
NATIVE_WEAPON_NAME = 0x7AA1C455
GALE_SLOT = 21
GALE_SLOT_NAME = 0x749FE5D1
LOCATOR = re.compile(rb'(?=\xff{8})')


class UnsupportedSave(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise UnsupportedSave(message)


def exactly_one(values, label):
    values = list(values)
    require(len(values) == 1, f'Expected one {label}; found {len(values)}.')
    return values[0]


def field(fields, name, *, optional=False):
    values = [f for f in fields if f.name == name and f.present]
    if optional and not values:
        return None
    return exactly_one(values, name)


def value(f):
    require(f.editable and f.end_offset > f.start_offset, f'Unknown scalar encoding for {f.name}.')
    return int(f.value_repr)


def item_key(item):
    return value(field(item.child_fields, '_itemKey'))


def item_slot(item):
    return value(field(item.child_fields, '_slotNo'))


def unpack_u32(raw, position):
    return struct.unpack_from('<I', raw, position)[0]


@dataclass
class Layout:
    raw: bytes
    schema: dict
    toc: dict
    types: list

    @classmethod
    def read(cls, raw):
        schema = parse_schema(raw)
        types = schema['types']
        toc = parse_toc(raw, schema['schema_end'], [t.name for t in types])
        require(toc['stream_size'] == len(raw) and len(toc['entries']) == toc['toc_count'],
                'Unexpected PARC table of contents.')
        end = schema['schema_end'] + 12 + 20 * toc['toc_count']
        for entry in sorted(toc['entries'], key=lambda entry: entry.data_offset):
            require(end <= entry.data_offset and entry.data_size > 0, 'Invalid PARC block bounds.')
            end = entry.data_offset + entry.data_size
        require(end <= len(raw), 'Truncated PARC payload.')
        return cls(raw, schema, toc, types)

    def get_blocks(self, names=None):
        entries = self.toc['entries']
        if names is not None:
            entries = [e for e in entries if e.class_name in names]
        blocks = decode_object_blocks(self.raw, entries, self.types)
        require(len(blocks) == len(entries), 'A PARC block failed to decode.')
        return {block.entry_index: block for block in blocks}


def direct_item_list(raw, parent, name):
    list_field = field(parent.child_fields, name)
    elements = list_field.list_elements
    require(elements is not None and len(elements) == list_field.list_count,
            f'Incomplete item list {name}.')
    header = list_field.start_offset
    require(list_field.list_header_size == 18 and list_field.list_prefix_u8 == 0
            and list_field.list_count < (1 << 24)
            and raw[header:header + 18] == b'\0' + list_field.list_count.to_bytes(3, 'little') + bytes(14),
            f'Unknown item list header for {name}.')
    end = header + list_field.list_header_size
    for element in elements:
        require(element.child_type_name == 'ItemSaveData' and element.start_offset == end
                and element.end_offset > end and element.child_fields,
                f'Unexpected ItemSaveData layout in {name}.')
        end = element.end_offset
    require(end == list_field.end_offset, f'Unexpected trailing data in {name}.')
    return list_field


@dataclass
class ItemList:
    block: object
    owner: object
    items: object


@dataclass
class Move:
    source: ItemList
    destination: ItemList
    item: object
    slot: int
    wrapper: object = None


def iter_fields(fields):
    for f in fields or ():
        if f.present:
            yield f
            yield from iter_fields(f.child_fields)
            yield from iter_fields(f.list_elements)


def locators(layout):
    if hasattr(layout, '_verified_locators'):
        return layout._verified_locators
    raw = layout.raw
    known = set()
    for block in layout.get_blocks().values():
        for f in iter_fields(block.fields):
            if f.child_payload_offset:
                p = f.child_payload_offset - 4
                require(f.start_offset <= p <= f.end_offset - 4 and unpack_u32(raw, p) == p + 4,
                        'Unsupported nonlocal PARC locator.')
                known.add(p)
    for match in LOCATOR.finditer(raw):
        p = match.start() + 8
        if p + 4 <= len(raw) and unpack_u32(raw, p) == p + 4:
            known.add(p)
    layout._verified_locators = frozenset(known)
    return layout._verified_locators


def open_empty_fist_inventory(layout, destination):
    """Expand the native omitted-list encoding in memory. The existing move fills it."""
    raw = layout.raw
    owner = destination.owner
    fields = owner.child_fields
    key = field(fields, '_inventoryKey')
    require(owner.child_type_name == 'InventoryElementSaveData' and value(key) == FIST_INVENTORY
            and [f.name for f in fields] == ['_inventoryKey', '_varyExpandSlotCount', '_itemList']
            and not fields[-1].present and fields[-1].meta_kind == 6
            and not owner.child_undecoded_ranges, 'Unknown schema for empty InvisibleInventory 14.')
    mask = owner.start_offset + 2
    index = fields[-1].field_index
    require(owner.child_mask_byte_count == 1 and raw[owner.start_offset:mask] == b'\x01\x00'
            and owner.child_mask_bytes in (b'\x01', b'\x03') and raw[mask:mask + 1] == owner.child_mask_bytes
            and index == 2 and raw[mask] & (1 << index) == 0, 'Unknown empty inventory field mask.')
    # In verified empty records the absent final list has a single 01 marker.
    # Populated records contain a normal counted list here and no trailing marker.
    start = max(f.end_offset for f in fields if f.present)
    trailer = owner.end_offset - 4
    require(raw[start:trailer] == b'\x01' and trailer == owner.child_payload_offset + owner.child_size_u32
            and unpack_u32(raw, trailer) == owner.child_size_u32, 'Unknown empty inventory marker or size.')
    header = bytes(18)
    delta = len(header) - (trailer - start)
    result = bytearray(raw[:start] + header + raw[trailer:])
    result[mask] |= 1 << index
    struct.pack_into('<I', result, trailer + delta, owner.child_size_u32 + delta)
    struct.pack_into('<I', result, layout.schema['schema_end'] + 8, len(result))
    for entry in layout.toc['entries']:
        offset = entry.data_offset + (delta if entry.data_offset >= trailer else 0)
        size = entry.data_size + (delta if entry.index == destination.block.entry_index else 0)
        struct.pack_into('<II', result, entry.entry_offset + 12, offset, size)
    pointers = set()
    for old in locators(layout):
        require(old + 4 <= start or old >= trailer, 'Unexpected pointer in the empty inventory marker.')
        new = old + (delta if old >= trailer else 0)
        if new != old:
            struct.pack_into('<I', result, new, new + 4)
        pointers.add(new)
    parsed = Layout.read(bytes(result))
    require(locators(parsed) == pointers, 'Empty inventory relocation verification failed.')
    return parsed


def apply_changes(layout, move, edits, *, as_layout=False):
    raw = layout.raw
    if move is None:
        result = bytearray(raw)
        for offset, data in edits.items():
            result[offset:offset + len(data)] = data
        return Layout.read(bytes(result)) if as_layout else bytes(result)

    a, z = move.item.start_offset, move.item.end_offset
    size = z - a
    destination = move.destination.items
    same_list = move.source.items.start_offset == destination.start_offset
    dest = next((i.start_offset for i in destination.list_elements
                 if i.start_offset != a and item_slot(i) > move.slot),
                destination.end_offset)
    if move.wrapper is not None:
        fixed = unwrap_player_item(layout, move, dest, edits)
        return fixed if as_layout else fixed.raw
    require(dest <= a or dest >= z, 'Overlapping source and destination lists.')
    if dest < a:
        result = bytearray(raw[:dest] + raw[a:z] + raw[dest:a] + raw[z:])
        new_start = dest
    else:
        result = bytearray(raw[:a] + raw[z:dest] + raw[a:z] + raw[dest:])
        new_start = dest - size

    def mapped(offset):
        if a <= offset < z:
            return new_start + offset - a
        if dest <= offset < a:
            return offset + size
        if z <= offset < dest:
            return offset - size
        return offset

    locs = locators(layout)
    for old in locs:
        new = mapped(old)
        if new != old:
            struct.pack_into('<I', result, new, new + 4)
    block_deltas = {}
    resizing = () if same_list else ((move.source, -size), (move.destination, size))
    for container, delta in resizing:
        owner = container.owner
        end = owner.child_payload_offset + owner.child_size_u32
        require(end == owner.end_offset - 4 and unpack_u32(raw, end) == owner.child_size_u32,
                'Unsupported parent size encoding.')
        struct.pack_into('<I', result, mapped(end), owner.child_size_u32 + delta)
        count = container.items.list_count + (1 if delta > 0 else -1)
        offset = mapped(container.items.start_offset + 1)
        result[offset:offset + 3] = count.to_bytes(3, 'little')
        index = container.block.entry_index
        block_deltas[index] = block_deltas.get(index, 0) + delta

    for entry in layout.toc['entries']:
        struct.pack_into('<II', result, entry.entry_offset + 12, mapped(entry.data_offset),
                         entry.data_size + block_deltas.get(entry.index, 0))
    slot = field(move.item.child_fields, '_slotNo')
    require(slot.end_offset - slot.start_offset == 2, 'Unsupported item slot encoding.')
    struct.pack_into('<H', result, mapped(slot.start_offset), move.slot)
    for offset, data in edits.items():
        new = mapped(offset)
        result[new:new + len(data)] = data
    fixed = bytes(result)
    parsed = Layout.read(fixed)
    require({mapped(p) for p in locs} == locators(parsed), 'PARC relocation verification failed.')
    return parsed if as_layout else fixed


def unwrap_player_item(layout, move, dest, edits):
    """Player equipment wraps each ItemSaveData. Keep the full item and remove its empty wrapper."""
    raw, wrapper, item = layout.raw, move.wrapper, move.item
    left, right = wrapper.start_offset, wrapper.end_offset
    a, z = item.start_offset, item.end_offset
    require([f.name for f in wrapper.child_fields if f.present] == ['_item']
            and not wrapper.child_undecoded_ranges and left < a < z < right
            and wrapper.child_payload_offset + 4 == a and z == right - 4,
            'Unsupported additional data in the equipped fist wrapper.')
    if dest < left:
        regions = [(0, dest), (a, z), (dest, left), (right, len(raw))]
    else:
        require(dest >= right, 'Destination overlaps equipment wrapper.')
        regions = [(0, left), (right, dest), (a, z), (dest, len(raw))]
    result = bytearray()
    offsets = []
    for start, end in regions:
        offsets.append((start, end, len(result) - start))
        result.extend(raw[start:end])

    def mapped(p):
        return next((p + delta for start, end, delta in offsets if start <= p < end), None)

    source, destination = move.source, move.destination
    field_list = source.items
    require(field_list.list_header_size == 18 and field_list.list_count == len(field_list.list_elements)
            and raw[field_list.start_offset:field_list.start_offset + 18]
            == b'\0' + field_list.list_count.to_bytes(3, 'little') + bytes(14),
            'Unknown player equipment list encoding.')
    for container, delta in ((source, -1), (destination, 1)):
        pos = mapped(container.items.start_offset + 1)
        result[pos:pos + 3] = (container.items.list_count + delta).to_bytes(3, 'little')
    owner = destination.owner
    end = owner.end_offset - 4
    require(end == owner.child_payload_offset + owner.child_size_u32 and unpack_u32(raw, end) == owner.child_size_u32,
            'Unknown destination container size.')
    struct.pack_into('<I', result, mapped(end), owner.child_size_u32 + z - a)
    deltas = {source.block.entry_index: left - right, destination.block.entry_index: z - a}
    for e in layout.toc['entries']:
        struct.pack_into('<II', result, e.entry_offset + 12, mapped(e.data_offset), e.data_size + deltas.get(e.index, 0))
    struct.pack_into('<I', result, layout.schema['schema_end'] + 8, len(result))
    pointers = set()
    for old in locators(layout):
        pos = mapped(old)
        if pos is not None:
            struct.pack_into('<I', result, pos, pos + 4)
            pointers.add(pos)
    for old, data in edits.items():
        pos = mapped(old)
        require(pos is not None, 'Reference inside removed equipment wrapper.')
        result[pos:pos + len(data)] = data
    slot = field(item.child_fields, '_slotNo')
    require(slot.end_offset - slot.start_offset == 2, 'Unsupported equipped slot encoding.')
    struct.pack_into('<H', result, mapped(slot.start_offset), move.slot)
    fixed = Layout.read(bytes(result))
    require(locators(fixed) == pointers, 'Player equipment relocation verification failed.')
    return fixed


def encode(save, raw):
    header = bytearray(save.raw_header)
    version, flags = struct.unpack_from('<HH', header, save_crypto.VERSION_OFFSET)
    require(version == 2 and flags == 0x80 and len(header) == save_crypto.HEADER_SIZE,
            'Only verified Steam SAVE v2 containers are supported.')
    key = save_crypto._generate_save_key(version)
    compressed = lz4.block.compress(raw, store_size=False)
    nonce = os.urandom(16)
    struct.pack_into('<II', header, save_crypto.UNCOMP_SIZE_OFFSET, len(raw), len(compressed))
    header[save_crypto.NONCE_OFFSET:save_crypto.NONCE_OFFSET + 16] = nonce
    header[save_crypto.HMAC_OFFSET:save_crypto.HMAC_OFFSET + 32] = save_crypto.compute_hmac(compressed, key)
    return bytes(header) + save_crypto.chacha20_crypt(compressed, nonce, key)


def is_live_path(path):
    return 'pearl abyss/cd/save/' in path.resolve().as_posix().casefold() + '/'


def run(args):
    source = args.save.resolve(strict=True)
    require(not is_live_path(source), 'Copy the save to a working folder outside the live game path first.')
    from load_payload import for_load
    original = source.read_bytes()
    payload = for_load(original)
    if payload is original:
        print('Healthy: no output written.')
        return
    if args.output is None:
        print('Recoverable. Use --output to write a separate repaired copy.')
        return
    destination = args.output.resolve()
    require(not is_live_path(destination) and not destination.exists(),
            'Output must be a new file outside the live game path.')
    require(destination.parent.is_dir(), 'Create the destination folder first.')
    with NamedTemporaryFile(dir=destination.parent, prefix='.restoration-', delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(payload)
            handle.close()
            require(temporary.read_bytes() == payload, 'Written candidate differs from verified bytes.')
            # Windows rename fails if another writer has already created the destination.
            os.rename(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)
    print(f'REPAIRED_TEST_COPY: {destination}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('save', type=Path, help='Copied save.save file')
    parser.add_argument('--output', type=Path, help='New file to write, outside the live save location')
    args = parser.parse_args()
    try:
        run(args)
    except (ValueError, OSError, struct.error, RuntimeError) as exc:
        print(f'NO_CHANGE: {exc}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
