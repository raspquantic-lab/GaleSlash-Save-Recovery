"""Compare complete physical item records independently of PARC relocation."""
from bisect import bisect_left
from collections import Counter
import hashlib
import struct

import migrate as m


def item_entries(layout):
    blocks = layout.get_blocks({'InventorySaveData', 'EquipmentSaveData', 'MercenaryClanSaveData'})
    for block in blocks.values():
        if block.class_name == 'EquipmentSaveData':
            for wrapper in m.field(block.fields, '_list').list_elements or []:
                item = m.field(wrapper.child_fields or [], '_item', optional=True)
                if item and item.child_fields:
                    yield 'player', 0, item
            continue
        inventory = block.class_name == 'InventorySaveData'
        list_name, owner_name, items_name, group = (
            ('_inventorylist', '_inventoryKey', '_itemList', 'inventory') if inventory else
            ('_mercenaryDataList', '_characterKey', '_equipItemList', 'actor'))
        owners = m.field(block.fields, list_name, optional=True)
        for owner in (owners.list_elements or []) if owners else []:
            owner_key = m.value(m.field(owner.child_fields, owner_name))
            items = m.field(owner.child_fields, items_name, optional=True)
            for item in (items.list_elements or []) if items else []:
                yield group, owner_key, item


def records(layout, moved_from):
    locators = sorted(m.locators(layout))
    items = Counter()
    target = []
    for group, owner, item in item_entries(layout):
        start, end = item.start_offset, item.end_offset
        blob = bytearray(layout.raw[start:end])
        for offset in locators[bisect_left(locators, start):bisect_left(locators, end)]:
            # An absolute self-pointer becomes the same record-relative value on both sides.
            struct.pack_into('<I', blob, offset - start, offset + 4 - start)
        slot, key = m.item_slot(item), m.item_key(item)
        number = m.value(m.field(item.child_fields, '_itemNo'))
        if key == m.FIST_ITEM:
            target.append((group, owner, slot, number))
            if moved_from and (group, owner, slot) == ('actor', m.DAMIANE, m.GALE_SLOT):
                group, owner, slot = 'inventory', m.FIST_INVENTORY, m.FIST_INVENTORY_POSITION
                slot_field = m.field(item.child_fields, '_slotNo')
                struct.pack_into('<H', blob, slot_field.start_offset - start, slot)
        items[group, owner, slot, key, number, hashlib.sha256(blob).digest()] += 1
    return items, target


def verify_items(before, after):
    old, source = records(before, True)
    new, dest = records(after, False)
    m.require(len(source) == 1 and source[0][:3] == ('actor', 4, 21), 'Ambiguous original fist.')
    uid = source[0][3]
    m.require(dest == [('inventory', 14, 0, uid)], 'Unexpected resulting fist or item number.')
    m.require(old == new, 'A complete equipment or inventory item record changed.')
    return uid, sum(old.values())
