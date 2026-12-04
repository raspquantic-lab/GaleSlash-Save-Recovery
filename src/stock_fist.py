"""Steam 3850 factory record and the persistent slot-scoped number sequence."""
import hashlib
import struct

import migrate as m

SCHEMAS = {
    'ItemSaveData': '88056fab1a310d161180d6427b78e45d8820adfe765eb65d798ba929564344a6',
    'ItemSocketSaveData': 'e69d7b3e6e39dfe5216d6c81e789d1784cd3b704839788850e636484b7bd2db8',
}
COUNTER_BLOCKS = {'InventorySaveData', 'EquipmentSaveData', 'MercenaryClanSaveData',
                  'StoreSaveData', 'QuestSaveData', 'FactionSaveData'}


def native_record(layout, timestamp, uid):
    from reconstruct import Image
    indexes = {}
    for name, signature in SCHEMAS.items():
        t = m.exactly_one((t for t in layout.types if t.name == name), name)
        fields = [(f.name, f.type_name, f.meta_kind, f.meta_size, f.meta_aux) for f in t.fields]
        m.require(hashlib.sha256(repr(fields).encode()).hexdigest() == signature,
                  'Unsupported stock fist or socket schema.')
        indexes[name] = t.index
    data = bytearray()
    pointers = []

    def header(mask, name):
        data.extend(struct.pack('<H', len(mask)) + mask + struct.pack('<HB', indexes[name], 0) + b'\xff' * 8)
        pointers.append(len(data))
        data.extend(struct.pack('<II', len(data) + 4, 0))

    # The stock bag record has five empty inline sockets. Recreate each local
    # locator from its actual position. No slot, account or item ID is embedded.
    header(bytes.fromhex('1f515a01'), 'ItemSaveData')
    data.extend(struct.pack('<IQIHQHB', 1, 0, m.FIST_ITEM, 0, 1, 65535, 5))
    data.extend(b'\0\x05' + bytes(16))
    for _ in range(5):
        header(b'\0', 'ItemSocketSaveData')
        data.extend(struct.pack('<I', 4))
    m.require(0 <= timestamp < (1 << 63), 'Invalid acquisition timestamp.')
    data.extend(b'\x01\x01' + struct.pack('<IIQQBI', m.FIST_ITEM, 1, 0, timestamp, 1, 208))
    m.require(len(data) == 233, 'Invalid native fist record length.')
    return Image(bytes(data), tuple(pointers), 29, 41, uid)


class NumberAllocation:
    def __init__(self, lobby, timestamp):
        self.source = lobby
        self.timestamp = timestamp
        self.candidate = None
        self.uid = None

    def issue(self, layout):
        from load_payload import decode
        m.require(self.source is not None, 'Issuing a new number requires lobby.save from the same slot.')
        wrapper = decode(self.source)
        lobby = m.Layout.read(bytes(wrapper.decompressed_blob))
        block = m.exactly_one(lobby.get_blocks({'LobbySaveData'}).values(), 'LobbySaveData')
        counter = m.field(block.fields, '_generateNo')
        m.require(counter.type_name == 'int64' and counter.end_offset-counter.start_offset == 8,
                  'Unknown lobby item number counter encoding.')
        previous = m.value(counter)
        m.require(0 < previous < (1 << 63)-1, 'Invalid or exhausted lobby number counter.')
        highest = previous
        from reconstruct import State, reservation_values
        state = State(layout)
        # Exclude the IDs being replaced. A stale tagged reservation can contain
        # a very large invalid number and should never advance the sequence.
        retired_offsets = {m.field(i.child_fields, '_itemNo').start_offset for _,_,i in state.fists}
        for owner, row in state.refs:
            k, sk, _, _, snap = reservation_values(row)
            if owner in (4, 'player') and m.FIST_ITEM in (k, sk):
                for fields, name in ((row.child_fields, '_reserveItemNo'), (snap.child_fields if snap else [], '_itemNo')):
                    ref = m.field(fields, name, optional=True)
                    if ref:
                        retired_offsets.add(ref.start_offset)
        for b in layout.get_blocks(COUNTER_BLOCKS).values():
            for f in m.iter_fields(b.fields):
                if f.editable and f.start_offset not in retired_offsets and f.name in ('_itemNo', '_reserveItemNo', '_mercenaryNo', '_recoveryItemNo'):
                    n = m.value(f)
                    if 0 < n < (1 << 63):
                        highest = max(highest, n)
        candidate = highest + 1
        while candidate < (1 << 63)-1:
            encoded = struct.pack('<Q', candidate)
            if encoded not in layout.raw and encoded not in lobby.raw:
                break
            candidate += 1
        m.require(candidate < (1 << 63)-1, 'Native shared number sequence is exhausted.')
        new_raw = lobby.raw[:counter.start_offset] + encoded + lobby.raw[counter.end_offset:]
        new_lobby = m.encode(wrapper, new_raw)
        check = m.Layout.read(bytes(decode(new_lobby).decompressed_blob))
        fresh = m.exactly_one(check.get_blocks({'LobbySaveData'}).values(), 'LobbySaveData')
        m.require(check.raw == new_raw and m.value(m.field(fresh.fields, '_generateNo')) == candidate,
                  'Updated lobby counter failed verification.')
        self.candidate = new_lobby
        self.uid = candidate
        return candidate
