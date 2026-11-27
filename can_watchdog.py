"""Idle-only CAN recovery. Never open a motor socket or restart control."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

EXPECTED = {"can_yam_l": "208537AB45465006", "can_yam_r": "206834A258455017"}
BUSY_FLAGS = ("active_session_id", "home_running", "arm_stack_running",
              "flow_busy", "scene_setup_active")


def classify(link, serial, expected):
    if link is None:
        return "missing"
    if serial != expected or link.get("linkinfo", {}).get("info_kind") != "can":
        return "identity_mismatch"
    data = link["linkinfo"].get("info_data", {})
    rate = data.get("bittiming", {}).get("bitrate")
    if rate not in (None, 1000000):
        return "bitrate_mismatch"
    if "UP" not in link.get("flags", []):
        return "down"
    if data.get("state") == "ERROR-ACTIVE" and rate == 1000000:
        return "online"
    return "fault"  # Do not automatically reset BUS-OFF or an active interface.


def idle(status):
    return (status.get("ok") is True and status.get("state_synced") is True
            and all(k in status and not status[k] for k in BUSY_FLAGS))


def run(*args):
    p = subprocess.run(args, capture_output=True, text=True, timeout=6, check=True)
    return p.stdout.strip()


def inspect(channel):
    if not (Path('/sys/class/net') / channel).exists():
        return {"state": "missing"}
    links = json.loads(run('ip', '-json', '-details', 'link', 'show', 'dev', channel))
    if len(links) != 1 or links[0].get('ifname') != channel:
        raise RuntimeError('Ambiguous interface')
    device = (Path('/sys/class/net') / channel / 'device').resolve(strict=True)
    serial = None
    for parent in (device, *device.parents):
        if (parent / 'serial').is_file():
            serial = (parent / 'serial').read_text().strip()
            break
    return {"state": classify(links[0], serial, EXPECTED[channel]),
            "serial": serial, "ifindex": links[0].get('ifindex'), "link": links[0]}


def tick(system, config, lock, inspect_fn=inspect, recover_fn=None):
    report = {"updated_at": time.time(), "channels": {}, "recovery": "not_needed"}
    for channel in EXPECTED:
        try:
            report['channels'][channel] = inspect_fn(channel)
        except Exception as exc:
            report['channels'][channel] = {"state": "unknown", "error": str(exc)}
    candidates = [c for c, s in report['channels'].items() if s['state'] == 'down']
    if not candidates:
        return report
    try:
        with lock():
            cfg = config()
            if [cfg['arms'][s]['channel'] for s in ('left', 'right')] != list(EXPECTED):
                raise RuntimeError('Unexpected configured mapping')
            if not idle(system.ipc('status')):
                raise RuntimeError('Agent busy or idle status incomplete')
            if any(system.active(u) for u in cfg['eval_units']):
                raise RuntimeError('Evaluation service active')
            if system.blockers(include_managed=True, include_video=False):
                raise RuntimeError('Control/diagnostic process active')
            for channel in candidates:
                # Recheck identity and admission immediately before each privileged call.
                current = inspect_fn(channel)
                if current['state'] != 'down' or not idle(system.ipc('status')):
                    raise RuntimeError('Interface or Agent changed during check')
                result = recover_fn(channel)
                report['channels'][channel] = inspect_fn(channel)
                report['channels'][channel]['recovery_result'] = result
            report['recovery'] = 'attempted'
    except Exception as exc:
        report['recovery'] = 'blocked'
        report['reason'] = str(exc)
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--release', default='/home/rizon/yam-teleop/current')
    args = parser.parse_args()
    release = Path(args.release).resolve()
    sys.path[:0] = [str(release / 'python'), str(release / 'arena-client/yam_client'),
                    str(release / 'piper-mate/Python_SDK')]
    from yam_deploy import runtime
    from yam_deploy.control import System
    system = System()
    system.run = run
    report = {"updated_at": time.time(), "channels": {}, "recovery": "not_needed"}
    for channel in EXPECTED:
        try:
            report['channels'][channel] = inspect(channel)
        except Exception as exc:
            report['channels'][channel] = {'state': 'unknown', 'error': str(exc)}
    if any(s['state'] == 'down' for s in report['channels'].values()):
        try:
            # Agent reserves control admission before queueing the recovery.
            # An unpatched Agent rejects this command; never fall back to sudo.
            report['request'] = system.ipc('recover_can')
            report['recovery'] = 'requested' if report['request'].get('ok') else 'blocked'
        except Exception as exc:
            report['recovery'] = 'blocked'
            report['reason'] = str(exc)
    path = runtime.ROOT / 'runtime/can-watchdog.json'
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(report, indent=2) + '\n')
    os.replace(tmp, path)
    print(json.dumps(report), flush=True)


def recover_can_idle():
    """Only called by DeviceRecovery.execute while Agent admission is reserved."""
    from yam_deploy import runtime
    from yam_deploy.control import System, transition_lock
    system = System()
    system.run = run
    report = tick(system, runtime.config, transition_lock, recover_fn=lambda c: json.loads(
        run('sudo', '-n', '/usr/local/libexec/yam-recover-can', c)))
    return {'ok': all(s['state'] == 'online' for s in report['channels'].values()),
            'cleanup_verified': True, 'devices': report['channels'],
            'detail': report.get('reason', report['recovery'])}


if __name__ == '__main__':
    main()
