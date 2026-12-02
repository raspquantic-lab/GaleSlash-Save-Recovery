"""Compare every physical item at its owner and position, including opaque item data."""
from bisect import bisect_left
from collections import Counter
import hashlib
import struct

import migrate as m


def elements(fields, name, optional=False):
    field = m.field(fields or [], name, optional=optional)
    if field is None:
        return []
    rows = field.list_elements or []
    m.require(field.list_count == len(rows) and field.list_header_size,
              f'Incomplete list {name}; cannot check ownership.')
    return rows


def item_entries(layout, blocks=None):
    if blocks is None:
        blocks = layout.get_blocks({'InventorySaveData', 'EquipmentSaveData', 'MercenaryClanSaveData'}).values()
    for block in blocks:
        if block.class_name == 'EquipmentSaveData':
            for wrapper in elements(block.fields, '_list'):
                item = m.field(wrapper.child_fields or [], '_item', optional=True)
                m.require(wrapper.child_fields and not wrapper.child_undecoded_ranges, 'Incomplete player equipment wrapper.')
                if item:
                    m.require(item.child_fields, 'Unreadable player equipment item.')
                    yield 'player', 0, item
            continue
        inventory = block.class_name == 'InventorySaveData'
        name, owner_name, items_name, group = (
            ('_inventorylist', '_inventoryKey', '_itemList', 'inventory') if inventory else
            ('_mercenaryDataList', '_characterKey', '_equipItemList', 'actor'))
        seen = set()
        for owner in elements(block.fields, name, optional=not inventory):
            m.require(owner.child_fields and not owner.child_undecoded_ranges,
                      f'Cannot verify all item lists of {group} owner.')
            owner_key = m.value(m.field(owner.child_fields or [], owner_name))
            m.require(not inventory or owner_key not in seen, f'Duplicate owner {group} {owner_key}.')
            seen.add(owner_key)
            for item in elements(owner.child_fields, items_name, optional=True):
                m.require(item.child_type_name == 'ItemSaveData' and item.child_fields,
                          f'Incomplete item in {group} {owner_key}.')
                yield group, owner_key, item
            if not inventory:
                for item in elements(owner.child_fields, '_inventoryItemList', optional=True):
                    m.require(item.child_type_name == 'ItemSaveData' and item.child_fields,
                              f'Incomplete personal inventory item of companion {owner_key}.')
                    yield 'actor inventory', owner_key, item


def records(layout):
    locators = sorted(m.locators(layout))
    items, target = Counter(), []
    for group, owner, item in item_entries(layout):
        start, end = item.start_offset, item.end_offset
        blob = bytearray(layout.raw[start:end])
        for offset in locators[bisect_left(locators, start):bisect_left(locators, end)]:
            struct.pack_into('<I', blob, offset - start, offset + 4 - start)
        slot, key = m.item_slot(item), m.item_key(item)
        uid = m.value(m.field(item.child_fields, '_itemNo'))
        if key == m.FIST_ITEM:
            f = m.field(item.child_fields, '_slotNo')
            blob[f.start_offset - start:f.end_offset - start] = bytes(f.end_offset - f.start_offset)
            target.append(((group, owner, slot), uid, hashlib.sha256(blob).digest()))
        else:
            items[group, owner, slot, key, uid, hashlib.sha256(blob).digest()] += 1
    return items, target


def verify_items(before, after):
    old, source = records(before)
    new, dest = records(after)
    m.require(old == new, 'A non-target physical item record changed.')
    m.require(len(source) == len(dest) == 1 and source[0][1:] == dest[0][1:],
              'Fist identity, attributes or unique instance count changed.')
    location, uid, _ = dest[0]
    group, owner, slot = location
    m.require(uid > 0 and ((group, owner) == ('inventory', m.FIST_INVENTORY)
              and 0 <= slot < m.FIST_INVENTORY_CAPACITY
              or location == ('actor', m.DAMIANE, m.NATIVE_WEAPON_SLOT)), 'Unexpected resulting fist location.')
    return uid, sum(old.values()) + 1, source[0][0], location
