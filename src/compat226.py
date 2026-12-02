"""Recover only the former Damiane hidden fist slot in verified save copies."""
import migrate as m

def plan(layout):
    changes=[]
    # Active player equipment uses a different record layout from the companion.
    player,=layout.get_blocks({'EquipmentSaveData'}).values()
    selection=m.field(player.fields,'_lastEquipSlotNameKey',optional=True)
    m.require(selection is None or m.value(selection)!=m.GALE_SLOT_NAME,'Unverified player hidden-slot selection')
    for e in m.field(player.fields,'_list').list_elements or []:
        it=m.field(e.child_fields or [],'_item',optional=True)
        if it and it.child_fields and m.item_key(it)==m.FIST_ITEM:
            m.require(m.item_slot(it)!=21,'Unsupported active-player slot-21 fist')
    clan,=layout.get_blocks({'MercenaryClanSaveData'}).values()
    roster=m.field(clan.fields,'_mercenaryDataList',optional=True)
    if roster is None:
        m.require(not clan.undecoded_ranges,'Unverified companion roster')
        return layout,changes
    m.require(roster.list_elements is not None and len(roster.list_elements)==roster.list_count,'Incomplete companion roster')
    actors=[m.value(m.field(e.child_fields,'_characterKey')) for e in roster.list_elements]
    if m.DAMIANE not in actors:return layout,changes
    fist=m.locate(layout)
    if not isinstance(fist,str):
        layout=m.Layout.read(m.migrate(layout,fist))
        changes.append('fist 21 -> native inventory 14')
    return layout,changes
