# Handoff: lock guard against USB drive resets (Claude), 2026-11-28 IST

Status: DONE 21:10 IST, files released. Backend suite: 402 tests, 401 pass. The one failure is
`test_forex_focus.FocusPolicyTests.test_server_starts_only_active_workers`. It fails because the server now starts the
`auto-paper-monitor` thread (auto trader). That test predates the auto trader, and this change doesn't touch it.
The supervisor and the server were restarted on the new code at 21:06 and 21:08.

User request: "2 aur 3 dono kar do". 2 = turn off USB power saving for the G: drive. 3 = the supervisor and the
worker re-check their file lock in every loop.

## Why
G: is a USB SanDisk exFAT drive. On some wakes from Modern Standby it resets (System log: `disk` Id 11, the disk
number goes DR1, DR2, DR3; `exfat` Id 141 "Delayed Write Failed"). Running processes keep dead handles, so the
supervisor's lock on `models/autopilot/service.lock` disappears and `service.log` writes fail silently. The next
`start.bat` then starts a second supervisor. That happened at 09:50 and 18:45 IST on 2026-11-28. The same thing
happens to `leader.lock`: after the 20:09 reset, the server's in-process worker thread became leader at 20:11.

## What changed
- Power plan (elevated): USB selective suspend is off on AC and DC. "Allow the computer to turn off this device"
  is unchecked for the SanDisk "USB Mass Storage Device", both "USB Root Hub (USB 3.0)" and both Intel xHCI
  controllers. The registry flags `EnhancedPowerManagementEnabled` / `SelectiveSuspendEnabled` / `AllowIdleIrpInD3`
  are 0 for the mass-storage device. Those flags take effect after the drive is replugged or the PC restarts.
- `app/lease_guard.py` (new): `Guard(path).check()` probes the lock through a fresh handle.
  - The lock is free: this process takes it back and the check returns `reacquired`.
  - The lock is held and `<lock>.owner` names another PID: the check returns `lost`.
  - Anything else returns `ok`. A drive that can't be opened also reads as `ok`.

  `reopen(handler)` drops a dead log stream, so the next record opens `service.log` again.
- `app/autopilot_service.py`: the supervisor checks every 15 s and before each launch. On `reacquired` it reopens
  the log and writes a warning. On `lost` it stops its worker and exits.
- `app/autopilot.py` `run()`: the leader checks once per loop. On `reacquired` it writes event `lease_reacquired`.
  On `lost` it writes `lease_lost`, stops its threads and goes back to waiting for the lock.
- New files next to the locks: `models/autopilot/service.lock.owner` and `leader.lock.owner` (the PID). Both are
  gitignored with `models/autopilot/`, and backups don't include them (suffix).
- `tests/test_lease_guard.py`: 8 tests. They cover reacquire after a closed handle, `lost` when another holder owns
  the lock, an unreadable owner file, a missing drive, a dead log stream, the supervisor stopping, and the worker
  leaving leadership.
