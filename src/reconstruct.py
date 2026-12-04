"""Restore one stock Damiane fist in an immutable snapshot of one slot."""
from dataclasses import dataclass, replace
import struct

import migrate as m
from compat226 import classify_reservations, elements, inspect, number, plan, reservations, set_number
from verify227_records import item_entries, records, verify_items


def valid_uid(uid):
    return uid is not None and 0 < uid < (1 << 64) - 1


def relative_bytes(layout, record):
    start, end = record.start_offset, record.end_offset
    data = bytearray(layout.raw[start:end])
    pointers = {f.child_payload_offset - start - 4 for f in m.iter_fields([record]) if f.child_payload_offset}
    for match in m.LOCATOR.finditer(data):
        off = match.start() + 8
        if off + 4 <= len(data) and m.unpack_u32(data, off) == start + off + 4:
            pointers.add(off)
    for off in pointers:
        m.require(0 <= off <= len(data)-4 and m.unpack_u32(data, off) == start + off + 4,
                  'Unknown item pointer format.')
        struct.pack_into('<I', data, off, off+4)
    return data, tuple(sorted(pointers))


@dataclass(frozen=True)
class Image:
    # All attributes remain in shape. Only UID, slot and absolute pointers are normalized.
    shape: bytes
    pointers: tuple
    id_offset: int
    slot_offset: int
    uid: int

    @classmethod
    def read(cls, layout, item):
        f = item.child_fields
        m.require(item.child_type_name == 'ItemSaveData' and not item.child_undecoded_ranges
                  and m.item_key(item) == m.FIST_ITEM and number(f,'_stackCount') == 1,
                  'Incomplete or nonstandard fist item record.')
        data, pointers = relative_bytes(layout, item)
        uid = m.field(f, '_itemNo')
        slot = m.field(f, '_slotNo')
        m.require(uid.end_offset-uid.start_offset == 8 and slot.end_offset-slot.start_offset == 2,
                  'Unknown item number or position encoding.')
        i, s = uid.start_offset-item.start_offset, slot.start_offset-item.start_offset
        data[i:i+8], data[s:s+2] = bytes(8), bytes(2)
        return cls(bytes(data), pointers, i, s, m.value(uid))

    def materialize(self, offset, slot):
        data = bytearray(self.shape)
        struct.pack_into('<Q', data, self.id_offset, self.uid)
        struct.pack_into('<H', data, self.slot_offset, slot)
        for p in self.pointers:
            struct.pack_into('<I', data, p, offset+p+4)
        return data


class State:
    def __init__(self, layout):
        blocks = {b.class_name:b for b in layout.get_blocks(
            {'EquipmentSaveData','InventorySaveData','MercenaryClanSaveData'}).values()}
        m.require(len(blocks)==3, 'Missing equipment or inventory blocks.')
        self.inventory = blocks['InventorySaveData']
        self.clan = blocks['MercenaryClanSaveData']
        self.player = blocks['EquipmentSaveData']
        self.actors = elements(self.clan.fields, '_mercenaryDataList', optional=True)
        self.damiane = m.exactly_one((a for a in self.actors if number(a.child_fields,'_characterKey')==4),
                                     'recruited Damiane')
        self.bag = m.exactly_one((b for b in elements(self.inventory.fields,'_inventorylist')
                                  if number(b.child_fields,'_inventoryKey')==14), 'native inventory 14')
        self.rows = list(item_entries(layout, blocks.values()))
        self.fists = [(g,o,i) for g,o,i in self.rows if m.item_key(i)==m.FIST_ITEM]
        self.other_ids = {number(i.child_fields,'_itemNo') for g,o,i in self.rows if m.item_key(i)!=m.FIST_ITEM}
        self.refs = list(reservations(self.player, self.actors))

def reservation_values(record):
    fields = record.child_fields
    snapshot = m.field(fields,'_reserveItem',optional=True)
    inner = snapshot.child_fields if snapshot else []
    return (number(fields,'_itemKey'),number(inner,'_itemKey'),
            number(fields,'_reserveItemNo'),number(inner,'_itemNo'),snapshot)


def resize_list(layout, block, owner, items, offset, end, data, increment):
    """Insert or erase one complete inline element and relocate all later object pointers."""
    delta = len(data)-(end-offset)
    raw = bytearray(layout.raw[:offset]+data+layout.raw[end:])
    def mapped(pos):
        m.require(not offset <= pos < end, 'A required offset falls in a removed record.')
        return pos + (delta if pos>=end else 0)
    count = items.list_count + increment
    m.require(0 <= count < 1<<24 and items.list_header_size==18
              and layout.raw[items.start_offset:items.start_offset+18]==b'\0'+items.list_count.to_bytes(3,'little')+bytes(14),
              'Unrecognized source or destination list header.')
    p = mapped(items.start_offset+1)
    raw[p:p+3] = count.to_bytes(3,'little')
    if owner is not None:
        tail = owner.end_offset-4
        m.require(tail==owner.child_payload_offset+owner.child_size_u32 and m.unpack_u32(layout.raw,tail)==owner.child_size_u32,
                  'Unknown enclosing record size.')
        struct.pack_into('<I',raw,mapped(tail),owner.child_size_u32+delta)
    struct.pack_into('<I',raw,layout.schema['schema_end']+8,len(raw))
    for e in layout.toc['entries']:
        struct.pack_into('<II',raw,e.entry_offset+12,mapped(e.data_offset),e.data_size+(delta if e.index==block.entry_index else 0))
    for old in m.locators(layout):
        if old>=end:
            p=mapped(old)
            struct.pack_into('<I',raw,p,p+4)
    return m.Layout.read(bytes(raw))


def insert_fist(layout, image):
    s = State(layout)
    if m.field(s.bag.child_fields,'_itemList',optional=True) is None:
        layout = m.open_empty_fist_inventory(layout,m.ItemList(s.inventory,s.bag,None))
        s = State(layout)
    items=m.direct_item_list(layout.raw,s.bag,'_itemList')
    _, reserved=classify_reservations(s.player,s.actors,image.uid,False)
    taken=[m.item_slot(i) for i in items.list_elements]
    m.require(taken==sorted(set(taken)) and all(0<=n<m.FIST_INVENTORY_CAPACITY for n in taken),
              'Invalid existing native positions.')
    choices=sorted(set(range(m.FIST_INVENTORY_CAPACITY))-set(taken)-reserved)
    m.require(choices,'No free unreserved native position for the reconstructed fist.')
    slot=choices[0]
    start=next((i.start_offset for i in items.list_elements if m.item_slot(i)>slot),items.end_offset)
    return resize_list(layout,s.inventory,s.bag,items,start,start,image.materialize(start,slot),1)


def location(row):
    g,o,i=row
    return (g,o,m.item_slot(i))


def canonical(row):
    g,o,pos=location(row)
    return (g,o)==('inventory',14) and 0<=pos<5 or (g,o,pos)==('actor',4,13)


def remove_duplicate(layout, row):
    s=State(layout)
    g,o,i=row
    start,end=i.start_offset,i.end_offset
    if g=='player' and m.item_slot(i)==21:
        items=m.field(s.player.fields,'_list')
        wrapper=m.exactly_one((w for w in items.list_elements if w.start_offset<start<end<w.end_offset),'legacy equipment wrapper')
        m.require([f.name for f in wrapper.child_fields if f.present]==['_item'] and not wrapper.child_undecoded_ranges
                  and wrapper.child_payload_offset+4==start and end==wrapper.end_offset-4,'Unknown additional wrapper fields.')
        return resize_list(layout,s.player,None,items,wrapper.start_offset,wrapper.end_offset,b'',-1)
    if g=='inventory':
        owner=m.exactly_one((b for b in elements(s.inventory.fields,'_inventorylist')
                            if number(b.child_fields,'_inventoryKey')==o),'source inventory')
        block,name=s.inventory,'_itemList'
    else:
        m.require(o==4 and (g=='actor inventory' or g=='actor' and m.item_slot(i) in (13,21)),
                  'Duplicate belongs to a different character or unknown equipment slot.')
        block,owner=s.clan,s.damiane
        name='_equipItemList' if g=='actor' else '_inventoryItemList'
    items=m.direct_item_list(layout.raw,owner,name)
    m.require(any(x.start_offset==start and x.end_offset==end for x in items.list_elements),'Duplicate ownership changed.')
    return resize_list(layout,block,owner,items,start,end,b'',-1)


def other_number_owners(layout, ids):
    """Other objects in the shared item/companion sequence, including stored items."""
    from stock_fist import COUNTER_BLOCKS
    found = set()
    for block in layout.get_blocks(COUNTER_BLOCKS).values():
        for field in m.iter_fields(block.fields):
            if field.name == '_mercenaryNo' and field.editable and m.value(field) in ids:
                found.add(m.value(field))
            if field.child_type_name != 'ItemSaveData':
                continue
            n = number(field.child_fields, '_itemNo')
            if n in ids and number(field.child_fields, '_itemKey') not in (None, 0, m.FIST_ITEM):
                found.add(n)
    return found


def repair_ids(state, uid, old_ids, unrelated_ids):
    edits={}
    for owner,r in state.refs:
        key,sk,outer,inner,snap=reservation_values(r)
        keys={key,sk}-{None,0}
        ids={outer,inner}-{None,0}
        if m.FIST_ITEM not in keys:
            if not keys and owner in (4,'player') and number(r.child_fields,'_equipSlotNo') == 21 and ids and ids <= old_ids-unrelated_ids:
                pass  # Typed numbers and the obsolete equip slot identify this reservation.
            else:
                m.require(not ((ids & old_ids)-unrelated_ids), 'An unclassified reservation uses an affected item number.')
                continue
        m.require(owner in (4,'player'), 'Conflicting reservation ownership.')
        if keys - {m.FIST_ITEM}:
            m.require(outer == inner == uid, 'Conflicting reference keys and item numbers.')
        for fields in (r.child_fields, snap.child_fields if snap else []):
            if number(fields, '_itemKey') is not None:
                set_number(edits, fields, '_itemKey', m.FIST_ITEM)
        for fields,name in ((r.child_fields,'_reserveItemNo'),(snap.child_fields if snap else [],'_itemNo')):
            if number(fields,name) is not None:
                set_number(edits,fields,name,uid)
    for a in state.actors:
        old=number(a.child_fields,'_recoveryItemNo')
        if old in old_ids-{uid} and old not in unrelated_ids:
            m.require(a is state.damiane,'Ambiguous companion recovery item number.')
            set_number(edits,a.child_fields,'_recoveryItemNo',uid)
    return edits


def rebuild(layout, allocation):
    from stock_fist import native_record
    state = State(layout)
    targets = state.fists
    images = [Image.read(layout, item) for _, _, item in targets]
    physical_ids = {image.uid for image in images if valid_uid(image.uid)}
    tagged_ids = set()
    unrelated_ids = set(state.other_ids)
    for owner, record in state.refs:
        k, sk, outer, inner, _ = reservation_values(record)
        ids = {n for n in (outer, inner) if valid_uid(n)}
        if m.FIST_ITEM in (k, sk):
            m.require(owner in (4, 'player'), 'A different companion owns a fist reservation.')
            tagged_ids.update(ids)
        elif k or sk or number(record.child_fields, '_equipSlotNo') != 21 or owner not in (4,'player'):
            unrelated_ids.update(ids)
    other_companion_ids = {number(a.child_fields, '_mercenaryNo') for a in state.actors}
    unrelated_ids.update(other_companion_ids)
    old_ids = physical_ids | tagged_ids
    unrelated_ids.update(other_number_owners(layout, old_ids) if old_ids else ())
    if targets:
        # Prefer the stock-position record, then a usable number with an
        # attributable reservation. Physical order breaks ties reproducibly.
        keeper = min(range(len(targets)), key=lambda n: (
            not canonical(targets[n]), images[n].uid in unrelated_ids or not valid_uid(images[n].uid),
            images[n].uid not in tagged_ids, targets[n][2].start_offset))
        chosen = images[keeper]
        if len(images) > 1 and len({im.shape for im in images}) > 1:
            # A different acquisition time is valid. Other changes in two alleged
            # stock fists require proof before discarding a physical record.
            for im in images:
                m.require(len(im.shape) == 233 and
                          native_record(layout, struct.unpack_from('<Q', im.shape, 220)[0], im.uid) == im,
                          'Divergent duplicate records cannot both be identified as native fists.')
    else:
        keeper = None
        m.require(valid_uid(number(state.damiane.child_fields, '_mercenaryNo')),
                  'Damiane has no recruited companion identity.')
        chosen = None
    if chosen is None or not valid_uid(chosen.uid) or chosen.uid in unrelated_ids:
        m.require(allocation is not None, 'New item number requires the slot lobby.')
        uid = allocation.issue(layout)
        chosen = (replace(chosen, uid=uid) if chosen else
                  native_record(layout, allocation.timestamp, uid))
    uid = chosen.uid
    edits = repair_ids(state, uid, old_ids, unrelated_ids)
    if targets:
        set_number(edits, targets[keeper][2].child_fields, '_itemNo', uid)
    fixed = m.apply_changes(layout, None, edits, as_layout=True) if edits else layout
    for index in reversed(range(len(targets))):
        if index != keeper:
            fixed = remove_duplicate(fixed, State(fixed).fists[index])
    if not targets:
        fixed = insert_fist(fixed, chosen)
    m.require(fixed is not layout, 'No attributable correction found.')
    fixed, _ = plan(fixed)
    return fixed, chosen


def recover(layout, allocation=None):
    try:
        fixed,changed=plan(layout)
        state = State(fixed)
        uid = number(state.fists[0][2].child_fields, '_itemNo')
        if other_number_owners(fixed, {uid}):
            raise m.UnsupportedSave('Unique item number also belongs to another stored item or companion.')
    except m.UnsupportedSave as exc:
        if not str(exc).startswith(('Missing Damiane fist','Duplicate Damiane fist','Unique item number',
                                    'Incomplete fist record','Conflicting item key or unique','A fist reservation lacks')):
            raise
        fixed,chosen=rebuild(layout,allocation)
        original,_=records(layout)
        other,target=records(fixed)
        m.require(original==other and len(target)==1,'A non-target item or final fist count changed.')
        result=State(fixed)
        m.require(Image.read(fixed,result.fists[0][2])==chosen and canonical(result.fists[0])
                  and inspect(fixed)==(None,{}),'Reconstructed fist identity or final state failed verification.')
        verify_references(layout,fixed,chosen.uid,check_identity_scope=True)
        return fixed, ('Reconstructed',chosen.uid,sum(other.values())+1,location(result.fists[0]))
    if not changed:
        return layout,None
    uid,count,old,new=verify_items(layout,fixed)
    verify_references(layout,fixed,uid)
    return fixed,('Repaired',uid,count,new)


def verify_references(before, after, final_uid, *, check_identity_scope=False):
    previous, current = State(before), State(after)
    affected={number(i.child_fields,'_itemNo') for _,_,i in previous.fists} | {final_uid}
    for _, record in previous.refs:
        k, sk, outer, inner, _ = reservation_values(record)
        if m.FIST_ITEM in (k, sk):
            affected.update((outer, inner))
    affected={n for n in affected if valid_uid(n)}
    m.require(len(previous.refs)==len(current.refs), 'Reservation count changed.')
    for (owner, left),(new_owner,right) in zip(previous.refs,current.refs):
        m.require(owner==new_owner,'Reservation owner changed.')
        k,sk,uid,suid,snapshot=reservation_values(left)
        linked=(m.FIST_ITEM in (k,sk) or (not k and not sk and bool(({uid,suid} & affected)-previous.other_ids)))
        signatures=[]
        for layout,rec in ((before,left),(after,right)):
            blob,_=relative_bytes(layout,rec)
            if linked:
                snap=m.field(rec.child_fields,'_reserveItem',optional=True)
                for fields,names in [(rec.child_fields,('_itemKey','_reserveItemNo','_inventoryType','_inventorySlotNo','_equipSlotNo')),
                                     (snap.child_fields if snap else [],('_itemKey','_itemNo','_slotNo'))]:
                    for name in names:
                        f=m.field(fields,name,optional=True)
                        if f:
                            blob[f.start_offset-rec.start_offset:f.end_offset-rec.start_offset]=bytes(f.end_offset-f.start_offset)
            signatures.append(blob)
        m.require(signatures[0]==signatures[1],'An unrelated reservation or snapshot attribute changed.')
    retired=affected-{final_uid}-current.other_ids
    if retired:
        retired -= other_number_owners(after, retired)
    if retired or check_identity_scope:
        accounted={m.field(i.child_fields,'_itemNo').start_offset for g,o,i in current.fists}
        for owner,record in current.refs:
            key,sk,uid,suid,snap=reservation_values(record)
            if owner in (4,'player') and m.FIST_ITEM in (key,sk):
                for fields,name in ((record.child_fields,'_reserveItemNo'),(snap.child_fields if snap else [],'_itemNo')):
                    f=m.field(fields,name,optional=True)
                    if f:
                        accounted.add(f.start_offset)
        companion=m.field(current.damiane.child_fields,'_recoveryItemNo',optional=True)
        if companion:
            accounted.add(companion.start_offset)
        # Read every decodable typed ItemNo (including snapshots outside the equipped lists).
        for block in after.get_blocks().values():
            for f in m.iter_fields(block.fields):
                if f.type_name=='ItemNo' and f.editable:
                    m.require(m.value(f) not in retired,'A saved reference still uses a retired fist number.')
                    m.require(not check_identity_scope or m.value(f)!=final_uid or f.start_offset in accounted,
                              'The fist number also occurs outside its verified item and references.')
