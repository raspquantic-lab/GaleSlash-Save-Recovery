"""Repair active Crimson Desert save slots using the validated Gale conversion."""
import contextlib
import json
import msvcrt
import os
from datetime import datetime
from pathlib import Path
import re
import stat
import sys
import uuid

from native_io import digest, replace_file, require_closed_game, write_new
from load_payload import for_load
from verify227_records import verify_items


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


def repair(slot, backup):
    check_location(slot)
    target = slot / 'save.save'
    original = contents(target)
    verified = []

    def verify(before, after):
        verified.append(verify_items(before, after))

    result = for_load(original, verify_change=verify)
    if result is original:
        return 'Healthy'
    (uid, count, old_location, new_location), = verified
    require_closed_game()
    backup.mkdir(parents=True, exist_ok=False)
    write_new(backup / 'save.save', original)
    lobby = slot / 'lobby.save'
    try:
        lobby.lstat()
    except FileNotFoundError:
        lobby_bytes = None
    else:
        lobby_bytes = contents(lobby)
        write_new(backup / 'lobby.save', lobby_bytes)
    receipt = {'source': str(target), 'original_sha256': digest(original),
               'repaired_sha256': digest(result), 'item_no': uid, 'verified_records': count,
               'original_location': old_location, 'verified_location': new_location}
    write_new(backup / 'receipt.json', json.dumps(receipt, ensure_ascii=False, indent=2).encode('utf8'))
    candidate = backup / 'candidate.tmp'
    displaced = backup / 'at-replacement.save'
    write_new(candidate, result)
    check_location(slot)
    if contents(target) != original or (contents(lobby) if lobby.exists() else None) != lobby_bytes:
        raise ValueError('The save changed after backup. The repair was canceled.')
    require_closed_game()
    try:
        replace_file(target, candidate, displaced)
    except OSError:
        # ReplaceFileW can move the old file aside before reporting a failure.
        if not target.exists() and displaced.exists():
            os.rename(displaced, target)  # Windows refuses to overwrite a newer file.
        raise
    try:
        actual_old = contents(displaced)
        actual_new = contents(target)
    except (OSError, ValueError) as exc:
        # Restore the exact displaced file if the candidate still occupies the slot.
        # Leave a concurrent writer's newer file in place.
        if contents(target) == result and displaced.is_file():
            replace_file(target, displaced, backup / 'at-rollback.save')
        raise ValueError(f'Unable to verify the replacement. Original backup: {backup}') from exc
    if actual_old != original or actual_new != result:
        if actual_new == result:
            # Preserve even a competing version that arrived during rollback.
            replace_file(target, displaced, backup / 'at-rollback.save')
        raise ValueError('The save changed during replacement. Check the backup for this slot.')
    # The original and its hash have already been independently backed up.
    with contextlib.suppress(OSError):
        displaced.unlink()
    return 'Recovered'


def scan(local):
    require_closed_game()
    publisher = local / 'Pearl Abyss'
    app = local / 'GaleSlashRecovery'
    app.mkdir(exist_ok=True)
    plain(app, directory=True)
    with (app / 'scan.lock').open('a+b') as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise RuntimeError('Another recovery scan is already running.') from exc
        slots, errors = discover(publisher)
        stamp = datetime.now().strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:8]
        session = app / 'Runs' / stamp
        session.mkdir(parents=True)
        counts = {'Recovered': 0, 'Healthy': 0, 'Failed': 0}
        with (session / 'Results.txt').open('x', encoding='utf-8-sig') as log:
            for folder, msg in errors:
                print(f'Could not scan folder  {folder}  {msg}', file=log)
            for index, slot in enumerate(slots, 1):
                relative = slot.relative_to(publisher)
                print(f'Scanning {index} of {len(slots)}   {relative}', flush=True)
                try:
                    state = repair(slot, session / 'Backups' / relative)
                    detail = ('Verified unique Damiane fist and checked saved references.' if state == 'Healthy'
                              else 'Verified item ID, full item records and saved references. See backup receipt.')
                except Exception as exc:
                    state, detail = 'Failed', str(exc)
                counts[state] += 1
                print(state, relative, detail, sep='  ', file=log, flush=True)
            summary = '   ·   '.join(f'{key}: {val}' for key, val in counts.items())
            if errors:
                summary += f'   ·   Folders that could not be scanned: {len(errors)}'
            if not slots and not errors:
                summary += '\nNo save slots found.'
            print(summary, file=log)
        print('RESULT', flush=True)
        print(summary, flush=True)
        print('Results log: ' + str(session / 'Results.txt'), flush=True)
        if (session / 'Backups').is_dir():
            print('Original backups: ' + str(session / 'Backups'), flush=True)


if __name__ == '__main__':
    try:
        scan(Path(os.environ['LOCALAPPDATA']))
    except Exception as exc:
        print('ERROR', flush=True)
        print(str(exc), flush=True)
        sys.exit(1)
