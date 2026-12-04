"""Classify physical ownership before choosing any repair or reporting Healthy."""
import migrate as m
from verify227_records import item_entries, elements


def number(fields, name):
    value = m.field(fields or [], name, optional=True)
    return m.value(value) if value else None


def set_number(edits, fields, name, wanted):
    field = m.field(fields or [], name, optional=True)
    m.require(field is not None, f'Cannot reconstruct an absent reference field {name}.')
    if m.value(field) != wanted:
        width = field.end_offset - field.start_offset
        m.require(width in (1, 2, 4, 8) and 0 <= wanted < 1 << (8 * width),
                  f'Unsupported reference encoding for {name}.')
        edits[field.start_offset] = wanted.to_bytes(width, 'little')


def reservations(player, actors):
    for record in elements(player.fields, '_useItemSaveList', optional=True):
        yield 'player', record
    for actor in actors:
        for record in elements(actor.child_fields, '_useItemReserveSlotSaveList', optional=True):
            yield number(actor.child_fields, '_characterKey'), record


def classify_reservations(player, actors, uid, player_hidden):
    linked, reserved = [], set()
    for owner, record in reservations(player, actors):
        fields = record.child_fields
        snapshot = m.field(fields, '_reserveItem', optional=True)
        content = snapshot.child_fields if snapshot else []
        keys = {number(fields, '_itemKey'), number(content, '_itemKey')} - {None, 0}
        numbers = {number(fields, '_reserveItemNo'), number(content, '_itemNo')} - {None, 0}
        bag = number(fields, '_inventoryType')
        slot = number(fields, '_inventorySlotNo')
        equip = number(fields, '_equipSlotNo')
        if m.FIST_ITEM in keys or uid in numbers:
            m.require(keys <= {m.FIST_ITEM} and numbers <= {uid},
                      'Conflicting item key or unique item number in a fist reservation.')
            m.require(uid in numbers, 'A fist reservation lacks a verifiable unique item number.')
            linked.append((owner, fields, content))
        else:
            if bag == m.FIST_INVENTORY and slot is not None:
                reserved.add(slot)
            if (owner == m.DAMIANE or owner == 'player' and player_hidden) and equip == m.GALE_SLOT:
                raise m.UnsupportedSave('An unrelated reservation still refers to Damiane equipment slot 21.')
    return linked, reserved


def inspect(layout):
    blocks = {b.class_name: b for b in layout.get_blocks(
        {'EquipmentSaveData', 'InventorySaveData', 'MercenaryClanSaveData'}).values()}
    m.require(len(blocks) == 3 and all(sum(e.class_name == n for e in layout.toc['entries']) == 1
                                       for n in blocks), 'Ambiguous inventory or equipment blocks.')
    player, bag_block, clan = (blocks[n] for n in ('EquipmentSaveData', 'InventorySaveData', 'MercenaryClanSaveData'))
    actors = elements(clan.fields, '_mercenaryDataList', optional=True)
    damiane = m.exactly_one((a for a in actors if number(a.child_fields, '_characterKey') == m.DAMIANE),
                            'Damiane companion record (may be unavailable before recruitment)')
    bags = elements(bag_block.fields, '_inventorylist')
    bag = m.exactly_one((b for b in bags if number(b.child_fields, '_inventoryKey') == m.FIST_INVENTORY),
                        'native InvisibleInventory (14)')
    items = list(item_entries(layout, blocks.values()))
    targets = [(g, o, it) for g, o, it in items if m.item_key(it) == m.FIST_ITEM]
    if not targets:
        raise m.UnsupportedSave('Missing Damiane fist in physical inventory and equipment. No original instance to move.')
    if len(targets) != 1:
        locations = ', '.join(f'{g} {o}/{m.item_slot(it)} ID {number(it.child_fields, "_itemNo")}'
                              for g, o, it in targets)
        raise m.UnsupportedSave(f'Duplicate Damiane fist instances: {locations}.')
    group, owner, item = targets[0]
    uid = number(item.child_fields, '_itemNo')
    slot = m.item_slot(item)
    m.require(uid is not None and 0 < uid < (1 << 64) - 1 and not item.child_undecoded_ranges
              and number(item.child_fields, '_stackCount') == 1, 'Incomplete fist record, invalid ID or stack count.')
    m.require(sum(number(it.child_fields, '_itemNo') == uid for _, _, it in items) == 1,
              f'Unique item number {uid} also belongs to another physical item.')
    in_bag = group == 'inventory' and owner == m.FIST_INVENTORY
    m.require(in_bag or sum((g,o,m.item_slot(it)) == (group,owner,slot) for g,o,it in items) == 1,
              f'Overlapping item positions at {group} {owner}/{slot}.')
    m.require(group == 'inventory' or (group == 'actor' and owner == m.DAMIANE
              and slot in (m.GALE_SLOT, m.NATIVE_WEAPON_SLOT)) or (group == 'player' and slot == m.GALE_SLOT)
              or (group == 'actor inventory' and owner == m.DAMIANE),
              f'Fist at {group} {owner}/{slot}: equipment ownership or slot mapping cannot be verified.')
    linked, reserved = classify_reservations(player, actors, uid, group == 'player')
    for actor in actors:
        if number(actor.child_fields, '_recoveryItemNo') == uid:
            m.require(actor is damiane, 'Another companion has an active recovery reference to this fist ID.')
    edits = {}
    for entry in elements(bag_block.fields, '_inventoryChangedItemDataList', optional=True):
        if number(entry.child_fields, '_itemKey') == m.FIST_ITEM:
            set_number(edits, entry.child_fields, '_changedInventoryKey', m.FIST_INVENTORY)
    native_items = elements(bag.child_fields, '_itemList', optional=True)
    positions = [m.item_slot(i) for i in native_items if i.start_offset != item.start_offset]
    m.require(len(set(positions)) == len(positions) and all(0 <= s < m.FIST_INVENTORY_CAPACITY for s in positions),
              'InvisibleInventory contains overlapping positions or positions outside the stock 0-4 range.')
    equipped = group == 'actor' and slot == m.NATIVE_WEAPON_SLOT
    move = None
    destination_slot = slot
    stock_position = in_bag and 0 <= slot < m.FIST_INVENTORY_CAPACITY and slot not in positions and slot not in reserved
    if not equipped and not stock_position:
        # Prefer the lowest unclaimed stock slot. Never move an occupant to make room.
        unused = sorted(set(range(m.FIST_INVENTORY_CAPACITY)) - set(positions) - reserved)
        occupants = ', '.join(f'{m.item_slot(i)}=item {m.item_key(i)}' for i in native_items)
        m.require(unused, f'No free unreserved position in InvisibleInventory 14 ({occupants}; reserved {sorted(reserved)}).')
        destination_slot = unused[0]
        m.require(positions == sorted(positions), 'Unverified ordering of existing InvisibleInventory records.')
        wrapper = None
        if group == 'player':
            wrappers = elements(player.fields, '_list')
            m.require(all(number(w.child_fields, '_occupiedSlotNo') != slot for w in wrappers),
                      'Another equipment wrapper claims the player fist slot.')
            wrapper = m.exactly_one((w for w in wrappers if w.start_offset < item.start_offset < w.end_offset),
                                    'player equipment wrapper for the fist')
            source = m.ItemList(player, None, m.field(player.fields, '_list'))
        elif group in ('actor', 'actor inventory'):
            list_name = '_equipItemList' if group == 'actor' else '_inventoryItemList'
            source = m.ItemList(clan, damiane, m.direct_item_list(layout.raw, damiane, list_name))
        else:
            parent = m.exactly_one((b for b in bags if number(b.child_fields, '_inventoryKey') == owner),
                                   'source inventory')
            source = m.ItemList(bag_block, parent, m.direct_item_list(layout.raw, parent, '_itemList'))
        existing = m.field(bag.child_fields, '_itemList', optional=True)
        dst = m.ItemList(bag_block, bag, m.direct_item_list(layout.raw, bag, '_itemList') if existing else None)
        move = m.Move(source, dst, item, destination_slot, wrapper)

    for fields, g, o in ((damiane.child_fields, 'actor', m.DAMIANE), (player.fields, 'player', 0)):
        if number(fields, '_lastEquipSlotNameKey') == m.GALE_SLOT_NAME:
            native = [i for kind, owner_key, i in items if (kind, owner_key) == (g, o) and m.item_slot(i) == m.NATIVE_WEAPON_SLOT]
            m.require(len(native) == 1, f'Hidden-slot selection in {g} has no unique equipped native weapon to select.')
            set_number(edits, fields, '_lastEquipSlotNameKey', m.NATIVE_WEAPON_NAME)

    for ref_owner, fields, snapshot in linked:
        m.require(ref_owner in ('player', m.DAMIANE), 'A different companion has a reservation for this fist.')
        for record, name, expected in ((fields, '_itemKey', m.FIST_ITEM), (fields, '_reserveItemNo', uid),
                                       (snapshot, '_itemKey', m.FIST_ITEM), (snapshot, '_itemNo', uid)):
            if number(record, name) == 0:
                set_number(edits, record, name, expected)
        if equipped:
            m.require(ref_owner == m.DAMIANE, 'An equipped fist reservation names a different equipment owner.')
            set_number(edits, fields, '_equipSlotNo', slot)
        else:
            # Rebind explicit, ID-matched reservations. No absent serialized fields are fabricated.
            set_number(edits, fields, '_inventoryType', m.FIST_INVENTORY)
            set_number(edits, fields, '_inventorySlotNo', destination_slot)
            if number(fields, '_equipSlotNo') not in (None, 65535):
                set_number(edits, fields, '_equipSlotNo', 65535)
        if number(snapshot, '_itemNo') == uid and number(snapshot, '_slotNo') is not None:
            set_number(edits, snapshot, '_slotNo', destination_slot)
    return move, edits


def plan(layout):
    move, edits = inspect(layout)
    if move is None and not edits:
        return layout, False
    if move is not None and move.destination.items is None:
        layout = m.open_empty_fist_inventory(layout, move.destination)
        move, edits = inspect(layout)
        m.require(move is not None and move.destination.items is not None
                  and move.destination.items.list_count == 0, 'Could not verify the new empty item list.')
    fixed = m.apply_changes(layout, move, edits, as_layout=True)
    next_move, next_edits = inspect(fixed)
    m.require(next_move is None and not next_edits, 'The corrected state did not pass the independent re-scan.')
    return fixed, True
