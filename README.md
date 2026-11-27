# Jarvis CAN watchdog

12 local tests pass. Not yet deployed or Linux/hardware validated.
Timer only requests Agent IPC recover_can, never calls sudo directly. Agent
reserves existing DeviceRecovery admission before queueing CAN-only work.
Start and recovery exclude one another; full device recovery remains unchanged.
Current serial mapping left=208537AB45465006, right=206834A258455017.
Missing devices are reported, DOWN interfaces recovered only when idle, BUS-OFF
and unknown identities are not automatically reset. No motion/session restart.

Clone this standalone repository into a separate checkout. Do not git pull into
the active release. Keep Teleop stopped throughout installation. Run as rizon,
not sudo. The default installer only checks compatibility; --apply writes the
patch and creates a rollback backup. Apply only after checks pass:
```
git clone https://github.com/mayatutu/jarvis-can-watchdog.git ~/jarvis-can-watchdog
cd ~/jarvis-can-watchdog
/home/rizon/yam-teleop/current/.venv/bin/python install.py
/home/rizon/yam-teleop/current/.venv/bin/python install.py --apply
```
Only after apply succeeds:
```
systemctl --user daemon-reload
systemctl --user restart yam-teleop-agent.service
systemctl --user enable --now yam-teleop-can-watchdog.timer
```
Agent restart may clear Teleop capability. Re-enable via local IPC enable after
State reconnect (does not start motors), then verify status:
```
/home/rizon/yam-teleop/current/.venv/bin/python - <<'PY'
import sys,json,time
sys.path.insert(0,'/home/rizon/yam-teleop/current/arena-client/yam_client')
from remote_teleop.teleop_ipc import default_socket_path,send_command
p=default_socket_path('SZ_YAM02')
print(json.dumps(send_command(p,'enable',timeout_sec=5),indent=2))
time.sleep(2)
print(json.dumps(send_command(p,'status',timeout_sec=5),indent=2))
PY
```
Check:
```
systemctl --user status yam-teleop-can-watchdog.timer --no-pager
cat /home/rizon/yam-teleop/runtime/can-watchdog.json
journalctl --user -u yam-teleop-can-watchdog.service -n 20 --no-pager
```
Wait for a timer tick; expected recovery after hotplug is missing/down -> online
while Agent stays idle. Do not deliberately unplug during motion. Camera, CAN
naming and calibration files are not changed. No Operator UI integration yet.

Rollback while Teleop stopped: disable timer, stop oneshot, restore printed
backup with rollback.py, daemon-reload and restart Agent:
```
systemctl --user disable --now yam-teleop-can-watchdog.timer
systemctl --user stop yam-teleop-can-watchdog.service
/home/rizon/yam-teleop/current/.venv/bin/python rollback.py /exact/printed/backup
systemctl --user daemon-reload
systemctl --user restart yam-teleop-agent.service
```
Use IPC enable afterward if capability is off. No database changes.

Limits: actual Linux/systemd/IPC/replug acceptance remains onsite. Existing
privileged helper checks name/type/rate, not an atomic USB identity binding;
preserve serial-based udev rules and do not rename interfaces during recovery.
Unmanaged external programs do not share Agent admission. Watchdog cannot fix
USB electrical faults. Online interface does not certify motor health.

Local verification (Python standard library only):
```
python -m unittest discover -s . -v
```
