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
FIST_INVENTORY_POSITION = 0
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
            and list_field.list_count < 256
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
class Recovery:
    inventory_block: object
    mercenary_block: object
    inventory: object
    damiane: object
    inventory_items: object
    equipment_items: object
    fist: object
    selection: object


def locate(layout):
    blocks = layout.get_blocks({'InventorySaveData', 'MercenaryClanSaveData', 'EquipmentSaveData'})
    inventory_block = exactly_one((b for b in blocks.values() if b.class_name == 'InventorySaveData'), 'inventory block')
    mercenary_block = exactly_one((b for b in blocks.values() if b.class_name == 'MercenaryClanSaveData'), 'companion block')
    companions = field(mercenary_block.fields, '_mercenaryDataList').list_elements
    damiane = exactly_one((entry for entry in companions if entry.child_fields
                           and (key := field(entry.child_fields, '_characterKey', optional=True))
                           and value(key) == DAMIANE), 'Damiane companion record')
    inventories = field(inventory_block.fields, '_inventorylist').list_elements
    inventory = exactly_one((entry for entry in inventories if entry.child_fields
                             and value(field(entry.child_fields, '_inventoryKey')) == FIST_INVENTORY),
                            'native fist inventory')
    eq = direct_item_list(layout.raw, damiane, '_equipItemList')
    items = direct_item_list(layout.raw, inventory, '_itemList')
    equipped = [i for i in eq.list_elements if item_key(i) == FIST_ITEM]
    owned = [i for i in items.list_elements if item_key(i) == FIST_ITEM]
    selection = field(damiane.child_fields, '_lastEquipSlotNameKey', optional=True)
    if not equipped:
        if len(owned) == 1 and (selection is None or value(selection) != GALE_SLOT_NAME):
            return 'STOCK_INVENTORY'
        player = exactly_one((b for b in blocks.values() if b.class_name == 'EquipmentSaveData'), 'player equipment block')
        weapon_items = field(player.fields, '_list').list_elements
        for element in weapon_items or []:
            candidate = field(element.child_fields or [], '_item', optional=True)
            if candidate and candidate.child_fields and item_key(candidate) == FIST_ITEM:
                if item_slot(candidate) == NATIVE_WEAPON_SLOT and not owned:
                    return 'STOCK_EQUIPPED'
                raise UnsupportedSave('The fist is stored in the active player equipment block in an unverified slot.')
        raise UnsupportedSave('The known slot-21 signature is absent and no verified stock fist location was found.')
    fist = exactly_one(equipped, 'Damiane fist in her equipment')
    if item_slot(fist) == NATIVE_WEAPON_SLOT and not owned and (selection is None or value(selection) != GALE_SLOT_NAME):
        return 'STOCK_EQUIPPED'
    require(item_slot(fist) == GALE_SLOT and not owned, 'Unexpected fist placement or duplicate fist.')
    require(not fist.child_undecoded_ranges and value(field(fist.child_fields, '_stackCount')) == 1,
            'Unexpected fist data.')
    require(all(item_slot(i) != FIST_INVENTORY_POSITION for i in items.list_elements),
            'The native fist inventory position is occupied.')
    require(items.list_count < 255, 'The destination list is full.')
    require(all(item_slot(a) < item_slot(b) for a, b in zip(items.list_elements, items.list_elements[1:])),
            'The native fist inventory layout is out of order.')
    require(selection is None or value(selection) != GALE_SLOT_NAME
            or any(item_slot(i) == NATIVE_WEAPON_SLOT for i in eq.list_elements),
            'The obsolete selection has no occupied native weapon slot to restore.')
    if selection is not None and value(selection) != GALE_SLOT_NAME:
        selection = None
    return Recovery(inventory_block, mercenary_block, inventory, damiane, items, eq, fist, selection)


def iter_fields(fields):
    for f in fields or ():
        if f.present:
            yield f
            yield from iter_fields(f.child_fields)
            yield from iter_fields(f.list_elements)


def locators(layout):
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
    return known


def migrate(layout, plan):
    raw = layout.raw
    entry = plan.fist
    a, z = entry.start_offset, entry.end_offset
    size = z - a
    dest = plan.inventory_items.start_offset + plan.inventory_items.list_header_size
    require(dest < a < z, 'Unexpected save block order.')
    locs = locators(layout)

    def mapped(p):
        if a <= p < z:
            return dest + p - a
        return p + size if dest <= p < a else p

    migrated = bytearray(raw[:dest] + raw[a:z] + raw[dest:a] + raw[z:])
    for p in locs:
        new = mapped(p)
        if p != new:
            struct.pack_into('<I', migrated, new, new + 4)
    for container, change in ((plan.inventory, size), (plan.damiane, -size)):
        end = container.child_payload_offset + container.child_size_u32
        require(end == container.end_offset - 4 and unpack_u32(raw, end) == container.child_size_u32,
                'The parent object has an unsupported size field.')
        struct.pack_into('<I', migrated, mapped(end), container.child_size_u32 + change)
    for list_field, change in ((plan.inventory_items, 1), (plan.equipment_items, -1)):
        migrated[mapped(list_field.start_offset + 1)] = list_field.list_count + change
    for e in layout.toc['entries']:
        offset = mapped(e.data_offset)
        size_delta = {plan.inventory_block.entry_index: size, plan.mercenary_block.entry_index: -size}.get(e.index, 0)
        struct.pack_into('<II', migrated, e.entry_offset + 12, offset, e.data_size + size_delta)
    source_slot = field(entry.child_fields, '_slotNo')
    require(source_slot.end_offset - source_slot.start_offset == 2, 'Unexpected fist slot width.')
    struct.pack_into('<H', migrated, mapped(source_slot.start_offset), FIST_INVENTORY_POSITION)
    if plan.selection is not None:
        require(plan.selection.end_offset - plan.selection.start_offset == 4, 'Unexpected selection width.')
        struct.pack_into('<I', migrated, mapped(plan.selection.start_offset), NATIVE_WEAPON_NAME)

    result = bytes(migrated)
    verified = Layout.read(result)
    require(locate(verified) == 'STOCK_INVENTORY', 'The repaired save did not reparse in the stock layout.')
    require({mapped(p) for p in locs} == locators(verified), 'PARC locator validation failed.')
    return result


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
    save = save_crypto.load_save_file(str(source))
    require(source.stat().st_size == save_crypto.HEADER_SIZE + save.original_compressed_size,
            'The input has an unsupported save footer.')
    layout = Layout.read(bytes(save.decompressed_blob))
    result = locate(layout)
    if isinstance(result, str):
        print(f'{result}: no output written.')
        return
    if args.output is None:
        print('AFFECTED: Damiane fist item is in slot 21. Use --output to write a separate repaired test save.')
        return
    destination = args.output.resolve()
    require(not is_live_path(destination) and not destination.exists(),
            'Output must be a new file outside the live game path.')
    require(destination.parent.is_dir(), 'Create the destination folder first.')
    fixed = migrate(layout, result)
    payload = encode(save, fixed)
    with NamedTemporaryFile(dir=destination.parent, prefix='.restoration-', delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(payload)
            handle.close()
            decoded = save_crypto.load_save_file(str(temporary))
            require(bytes(decoded.decompressed_blob) == fixed, 'Save container round trip failed.')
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
