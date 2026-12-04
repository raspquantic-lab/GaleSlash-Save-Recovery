"""Repair active Crimson Desert save slots using the validated Gale conversion."""
import tempfile
import json
import msvcrt
import os
from datetime import datetime
from pathlib import Path
import re
import stat
import sys
import struct
import uuid

from native_io import digest, require_closed_game, write_new
from load_payload import decode
import migrate as m
from reconstruct import recover
from stock_fist import NumberAllocation


def plain(path, directory=False):
    info = path.lstat()
    check = stat.S_ISDIR if directory else stat.S_ISREG
    if info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT or not check(info.st_mode):
        raise ValueError(f'Expected a regular file or folder at {path}.')
    return info


def contents(path):
    size = plain(path).st_size
    if not 0 < size <= 512 * 1024**2:
        raise ValueError('Unsupported save file size.')
    with path.open('rb') as stream:
        data = stream.read(size + 1)
    if len(data) != size:
        raise ValueError('The file size changed during the scan.')
    return data


def discover(publisher):
    slots, errors = [], []

    def children(folder):
        try:
            plain(folder, directory=True)
            return sorted(folder.iterdir())
        except OSError as exc:
            errors.append((folder, str(exc)))
        except ValueError as exc:
            errors.append((folder, str(exc)))
        return []

    if not publisher.exists():
        return slots, errors
    for game in children(publisher):
        if game.name.casefold() not in {'cd', 'cd_epic', 'cd_gamepass'}:
            continue
        try:
            plain(game, directory=True)
            root = game / 'save'
            root.lstat()
        except FileNotFoundError:
            continue
        except (ValueError, OSError) as exc:
            errors.append((game, str(exc)))
            continue
        for account in children(root):
            if not account.is_dir():
                continue
            # Steam uses a numeric account. Other storefronts may use a GUID.
            if not re.fullmatch(r'[0-9]+|[0-9a-fA-F]{32}|\{?[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}\}?', account.name):
                continue
            for slot in children(account):
                if re.fullmatch(r'slot[0-9]+', slot.name, re.I):
                    slots.append(slot)
    return slots, errors


def check_location(slot):
    for folder in (slot.parents[3], slot.parents[2], slot.parents[1], slot.parent, slot):
        plain(folder, directory=True)


def directory(parent, name):
    child=parent/name
    child.mkdir(exist_ok=True)
    plain(child,directory=True)
    return child


def lobby_bytes(slot):
    try:
        return contents(slot/'lobby.save')
    except FileNotFoundError:
        return None


def verify_copy(folder, original, lobby, fixed, allocation):
    for name in ('Original','Recovered'):
        plain(folder/name,directory=True)
    m.require(lobby_bytes(folder/'Original') == lobby, 'The archived lobby differs from the original.')
    archived_lobby = lobby_bytes(folder/'Recovered')
    if allocation.candidate is None:
        m.require(archived_lobby == lobby, 'Unexpected change to the recovered lobby.')
    else:
        m.require(archived_lobby is not None and
                  decode(archived_lobby).decompressed_blob == decode(allocation.candidate).decompressed_blob,
                  'The exported lobby counter does not match the reconstructed item.')
    m.require(contents(folder/'Original/save.save')==original,'The archived source copy did not verify.')
    actual=contents(folder/'Recovered/save.save')
    m.require(bytes(decode(actual).decompressed_blob)==fixed.raw,'The recovered copy did not verify.')
    receipt=json.loads(contents(folder/'receipt.json').decode('utf8'))
    if allocation.candidate is not None:
        m.require(receipt.get('lobby_sha256') == digest(lobby) and
                  receipt.get('recovered_lobby_sha256') == digest(archived_lobby), 'Lobby receipt mismatch.')
    m.require(receipt['source_sha256']==digest(original) and receipt['copy_sha256']==digest(actual),
              'The recovery receipt does not match these files.')


def export(slot, root):
    check_location(slot)
    original=contents(slot/'save.save')
    wrapper=decode(original)
    source=m.Layout.read(bytes(wrapper.decompressed_blob))
    lobby=lobby_bytes(slot)
    allocation=NumberAllocation(lobby, (slot/'save.save').stat().st_mtime_ns // 1_000_000_000)
    fixed,detail=recover(source, allocation)
    if detail is None:
        return 'Healthy','Verified native fist and saved references.'
    parent=root
    for part in slot.parts[-4:]:
        parent=directory(parent,part)
    source_hash=digest(original)
    identity=digest((source_hash+digest(fixed.raw)+(digest(lobby) if lobby is not None else '-')).encode())
    folder=parent/identity
    if folder.exists():
        plain(folder,directory=True)
        verify_copy(folder,original,lobby,fixed,allocation)
        return 'Existing copy',str(folder/'Recovered')
    stage=Path(tempfile.mkdtemp(dir=parent,prefix='.building-'))
    try:
        payload=m.encode(wrapper,fixed.raw)
        action,uid,count,location=detail
        for name,content in [('Original',original),('Recovered',payload)]:
            dest=directory(stage,name)
            write_new(dest/'save.save',content)
            if lobby is not None:
                write_new(dest/'lobby.save',allocation.candidate if name=='Recovered' and allocation.candidate else lobby)
        receipt=dict(version='1.2.0',action=action,source_sha256=source_hash,copy_sha256=digest(payload),
                     location=location,item_number=uid,verified_item_count=count)
        if allocation.candidate is not None:
            receipt.update(lobby_sha256=digest(lobby), recovered_lobby_sha256=digest(allocation.candidate))
        write_new(stage/'receipt.json',json.dumps(receipt,indent=2).encode())
        verify_copy(stage,original,lobby,fixed,allocation)
        check_location(slot)
        m.require(contents(slot/'save.save')==original and lobby_bytes(slot)==lobby,
                  'Source changed during copying. Run again after closing the game.')
        stage.rename(folder)
    finally:
        if stage.exists():
            for name in ('Original','Recovered'):
                child=stage/name
                if child.is_dir():
                    for file in ('save.save','lobby.save'):
                        (child/file).unlink(missing_ok=True)
                    child.rmdir()
            (stage/'receipt.json').unlink(missing_ok=True)
            stage.rmdir()
    return 'Recovered copy',str(folder/'Recovered')


def scan(local):
    require_closed_game()
    publisher=local/'Pearl Abyss'
    app=directory(local,'GaleSlashRecovery')
    with (app/'scan.lock').open('a+b') as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError as exc:
            raise RuntimeError('Another recovery scan is already running.') from exc
        slots,errors=discover(publisher)
        root=directory(app,'RecoveredCopies')
        session=directory(directory(app,'Runs'),datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8])
        counts={'Recovered copy':0,'Existing copy':0,'Healthy':0,'Failed':0}
        with (session/'Results.txt').open('x',encoding='utf-8-sig') as log:
            for folder,err in errors:
                print('Folder scan failed',folder,err,sep='  ',file=log)
            for n,slot in enumerate(slots,1):
                relative=slot.relative_to(publisher)
                print(f'Scanning {n} of {len(slots)}   {relative}',flush=True)
                try:
                    state,reason=export(slot,root)
                except Exception as exc:
                    state,reason='Failed',str(exc)
                counts[state]+=1
                print(state,relative,reason,sep='  ',file=log,flush=True)
            summary='   쨌   '.join(f'{k}: {v}' for k,v in counts.items())
            if errors:
                summary+=f'   쨌   Folder errors: {len(errors)}'
            print(summary,file=log)
        print('RESULT',summary,'Recovered copies: '+str(root),'Results log: '+str(session/'Results.txt'),sep='\n',flush=True)


if __name__=='__main__':
    try:
        scan(Path(os.environ['LOCALAPPDATA']))
    except Exception as exc:
        print('ERROR',str(exc),sep='\n',flush=True)
        sys.exit(1)


