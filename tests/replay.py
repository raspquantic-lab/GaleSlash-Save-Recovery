"""Read-only regression checks using a user's own copied 2.2.5 save."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import migrate as m
import save_crypto
from compat226 import elements, inspect, number, plan, set_number
from verify227_records import item_entries, verify_items
from load_payload import for_load


def scalar_copy(layout, item, name, value):
    edits = {}
    set_number(edits, item.child_fields, name, value)
    return m.Layout.read(m.apply_changes(layout, None, edits))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('copy', type=Path)
    args = parser.parse_args()
    content = args.copy.read_bytes()
    layout = m.Layout.read(bytes(save_crypto.load_save_bytes(content).decompressed_blob))
    move, _ = inspect(layout)
    if not move or move.slot != 0:
        parser.error('This regression fixture needs an existing misplaced fist and an unreserved free position 0.')
    others = [i for g, o, i in item_entries(layout) if (g, o) == ('inventory', 14) and m.item_slot(i) > 0]
    if not others:
        parser.error('This fixture also needs an item already in inventory 14 at a higher position.')
    inv, = layout.get_blocks({'InventorySaveData'}).values()
    bags = elements(inv.fields, '_inventorylist')
    native = next(b for b in bags if number(b.child_fields, '_inventoryKey') == 14)
    empty = next(b for b in bags if m.field(b.child_fields, '_itemList', optional=True) is None)
    edits = {}
    set_number(edits, native.child_fields, '_inventoryKey', number(empty.child_fields, '_inventoryKey'))
    set_number(edits, empty.child_fields, '_inventoryKey', 14)
    source = m.apply_changes(layout, None, edits, as_layout=True)
    fixed, changed = plan(source)
    assert changed and verify_items(source, fixed)[3] == ('inventory', 14, 0)
    assert inspect(fixed) == (None, {})
    print('PASS: the original fist fills a natively encoded empty inventory, preserving other items.')
    occupied = scalar_copy(layout, others[0], '_slotNo', 0)
    fixed, changed = plan(occupied)
    assert changed
    uid, count, source, dest = verify_items(occupied, fixed)
    assert dest[:2] == ('inventory', 14) and dest[2] > 0
    assert inspect(fixed) == (None, {})
    print('PASS: occupied zero preserved, original fist ID', uid, 'at', dest, 'records compared', count)
    unrelated = next(i for g, o, i in item_entries(fixed) if g == 'inventory' and o != 14)
    duplicate = scalar_copy(fixed, unrelated, '_itemKey', m.FIST_ITEM)
    try:
        inspect(duplicate)
    except m.UnsupportedSave as exc:
        assert 'Duplicate Damiane fist' in str(exc)
    else:
        raise AssertionError('Duplicate fist accepted')
    verified = []
    normal = for_load(content, lambda a, b: verified.append(verify_items(a, b)))
    assert len(verified) == 1 and for_load(normal) is normal
    assert args.copy.read_bytes() == content
    print('PASS: duplicate rejected, encoded candidate reopens, input unchanged.')


if __name__ == '__main__':
    main()
