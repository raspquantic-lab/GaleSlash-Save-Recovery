"""Run on a private copied stock Steam slot which has the fist at bag 14/0."""
import argparse
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import migrate as m
from compat226 import inspect, number, set_number
from load_payload import decode
from reconstruct import Image, State, recover, reservation_values, resize_list
from stock_fist import NumberAllocation, native_record
from verify227_records import records


def decoded(data):
    return m.Layout.read(bytes(decode(data).decompressed_blob))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('copy', type=Path)
    path = parser.parse_args().copy
    original, lobby = path.read_bytes(), path.with_name('lobby.save').read_bytes()
    baseline = decoded(original)
    state = State(baseline)
    (group, owner, fist), = state.fists
    assert (group, owner, m.item_slot(fist)) == ('inventory', 14, 0)
    image = Image.read(baseline, fist)
    time = struct.unpack_from('<Q', image.shape, 220)[0]
    assert native_record(baseline, time, image.uid) == image
    assert not any(m.FIST_ITEM in reservation_values(r)[:2] for _, r in state.refs)
    assert all(number(a.child_fields, '_recoveryItemNo') != image.uid for a in state.actors)
    assert recover(baseline)[1] is None
    print('Factory produces exactly the stock fist bytes and pointers; healthy input unchanged.', flush=True)
    bag = m.direct_item_list(baseline.raw, state.bag, '_itemList')
    missing = resize_list(baseline, state.inventory, state.bag, bag, fist.start_offset, fist.end_offset, b'', -1)
    assert not State(missing).fists
    equipment = m.direct_item_list(baseline.raw, state.damiane, '_equipItemList')
    assert 21 not in [m.item_slot(i) for i in equipment.list_elements]
    pos = next((i.start_offset for i in equipment.list_elements if m.item_slot(i)>21), equipment.end_offset)
    duplicate = resize_list(baseline, state.clan, state.damiane, equipment, pos, pos, image.materialize(pos,21), 1)
    other = next(i for g,o,i in state.rows if m.item_key(i) != m.FIST_ITEM and number(i.child_fields,'_itemNo') not in (0,None,2**64-1))
    edits = {}
    set_number(edits, fist.child_fields, '_itemNo', number(other.child_fields, '_itemNo'))
    collision = m.apply_changes(baseline, None, edits, as_layout=True)
    for label, case, minted in [('fully absent',missing,True),('legacy duplicate',duplicate,False),('number collision',collision,True)]:
        allocated = NumberAllocation(lobby, time)
        result, detail = recover(case, allocated)
        assert detail and (allocated.candidate is not None) == minted
        assert inspect(result) == (None,{}) and recover(result)[1] is None
        assert records(case)[0] == records(result)[0]
        (_, _, actual), = State(result).fists
        actual_id = number(actual.child_fields, '_itemNo')
        if minted:
            assert actual_id == allocated.uid and actual_id != image.uid
            assert struct.pack('<Q', actual_id) not in case.raw
            old, new = decoded(lobby), decoded(allocated.candidate)
            field = m.field(next(iter(old.get_blocks().values())).fields, '_generateNo')
            assert actual_id > m.value(field)
            assert old.raw[:field.start_offset]+struct.pack('<Q',actual_id)+old.raw[field.end_offset:] == new.raw
            # Replacing only the newly issued ID with the original must produce
            # the complete original stock save, including all unrelated bytes.
            patches = {}
            set_number(patches, actual.child_fields, '_itemNo', image.uid)
            assert m.apply_changes(result,None,patches) == baseline.raw
        else:
            assert result.raw == baseline.raw
        assert decoded(m.encode(decode(original),result.raw)).raw == result.raw
        print(label, 'PASS; stock bytes, scope, lobby and repeat scan checked.', flush=True)
    assert path.read_bytes() == original and path.with_name('lobby.save').read_bytes() == lobby


if __name__ == '__main__':
    main()
