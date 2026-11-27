"""Explicit local Jarvis install, with backups. Does not enable timer or restart Agent."""
import argparse
import ast
import hashlib
import json
from pathlib import Path
import shutil
import sys
from datetime import datetime, timezone


def replace_once(text, old, new):
    if text.count(old) != 1:
        raise RuntimeError('Installed source differs; refusing patch: ' + old[:70])
    return text.replace(old, new, 1)


def patch_sources(agent, recovery):
    agent = replace_once(agent,
        '        if cmd == "recover_devices":',
        '        if cmd == "recover_can":\n'
        '            return self._device_recovery.accept({"can_only": True}, local=True)\n'
        '        if cmd == "recover_devices":')
    recovery = replace_once(recovery,
        '"deadline": time.monotonic() + 55}',
        '"deadline": time.monotonic() + 55, "can_only": bool(local and payload.get("can_only"))}')
    recovery = replace_once(recovery,
        '                    result = recover_devices(deadline=deadline)',
        '                    if job.get("can_only"):\n'
        '                        from yam_deploy.can_watchdog import recover_can_idle\n'
        '                        result = recover_can_idle()\n'
        '                    else:\n'
        '                        result = recover_devices(deadline=deadline)')
    ast.parse(agent)
    ast.parse(recovery)
    return agent, recovery


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', type=Path, default=Path('/home/rizon/yam-teleop'))
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    release = (root/'current').resolve(strict=True)
    pkg = Path(__file__).resolve().parent
    agent = release/'arena-client/yam_client/remote_teleop/arena_agent.py'
    recovery = agent.with_name('device_recovery.py')
    before = {agent: agent.read_bytes(), recovery: recovery.read_bytes()}
    patched = patch_sources(*(before[p].decode('utf-8') for p in (agent,recovery)))
    files = {agent: patched[0].encode(), recovery: patched[1].encode()}
    files[release/'python/yam_deploy/can_watchdog.py'] = (pkg/'can_watchdog.py').read_bytes()
    files[root/'tools/can_watchdog.py'] = (pkg/'can_watchdog.py').read_bytes()
    units = Path.home()/'.config/systemd/user'
    for name in ('yam-teleop-can-watchdog.service','yam-teleop-can-watchdog.timer'):
        files[units/name] = (pkg/name).read_bytes()
    if not args.apply:
        print(json.dumps({'check':'passed','targets':[str(p) for p in files]},indent=2))
        return
    # Validate runtime readiness again immediately before installing; no actuation.
    sys.path[:0] = [str(release/'python'),str(release/'arena-client/yam_client')]
    from yam_deploy.control import System
    from can_watchdog import idle
    status = System().ipc('status')
    if not idle(status):
        raise RuntimeError('Stop Teleop first; Agent must be synchronized and idle')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    backup = root/'backups'/('can-watchdog-'+stamp)
    backup.mkdir(parents=True,exist_ok=False)
    receipt=[]
    for i,(p,data) in enumerate(files.items()):
        old=p.read_bytes() if p.exists() else None
        if p in before and old != before[p]:
            raise RuntimeError('Source changed during install')
        if old is not None:
            shutil.copy2(p,backup/str(i))
        receipt.append({'path':str(p),'backup':str(i) if old is not None else None,
                        'after':hashlib.sha256(data).hexdigest()})
    (backup/'receipt.json').write_text(json.dumps(receipt,indent=2))
    try:
        for p,data in files.items():
            p.parent.mkdir(parents=True,exist_ok=True)
            p.write_bytes(data)
    except BaseException:
        for item in receipt:
            p=Path(item['path'])
            if item['backup'] is not None:
                shutil.copy2(backup/item['backup'],p)
            else:
                p.unlink(missing_ok=True)
        raise
    print('Installed; backup: '+str(backup))
    print('Timer NOT enabled; Agent NOT restarted.')


if __name__ == '__main__':
    main()
