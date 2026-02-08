# Runbook

## Quick checks

```bash
python3 oa.py validate-config
python3 oa.py run
python3 oa.py ctl status
python3 oa.py ctl list
python3 oa.py info
```

Expected first-start behavior:
- `python3 oa.py ctl list` returns empty feature module list.
- `python3 oa.py ctl status` reports core status plus `feature modules: 0 installed, 0 enabled, 0 running`.
- `python3 oa.py ctl list --core` returns core services.

Validate exit codes:
- `0`: all checks passed
- `1`: warnings only with `--strict`
- `2`: validation errors

Diagnostics exit codes:
- `0`: diagnostics query succeeded
- `2`: daemon not reachable or diagnostics query failed

## Operation as task/daemon

```bash
python3 oa.py run
```

Stop with:
- `Ctrl+C` in foreground mode
- `SIGTERM` if managed by systemd/service manager

Startup source for enabled modules:
- default: `config/oa.json -> enabled_modules`
- with `registry.restore_on_start=true`: restore from `state/registry.json`

## systemd installation

1. Optional: create service user and group.
```bash
sudo useradd --system --home /home/<USER>/Projekte/order_assistant --shell /usr/sbin/nologin oa
sudo groupadd --force oa
```
2. Copy deployment files.
```bash
sudo cp deploy/oa.service /etc/systemd/system/oa.service
sudo cp deploy/oa.tmpfiles /etc/tmpfiles.d/oa.conf
```
3. Reload systemd and create runtime paths.
```bash
sudo systemctl daemon-reload
sudo systemd-tmpfiles --create
```
4. Enable and start service.
```bash
python3 oa.py validate-config --strict
sudo systemctl enable --now oa
```
5. Follow logs.
```bash
journalctl -u oa -f
```

Notes:
- `RuntimeDirectory=oa` in the service creates `/run/oa`.
- Default socket path is `/run/oa/oa.sock`.
- Without runtime directory, default fallback preference is `state/oa.sock`.
- Socket mode/group come from `config/oa.json -> control_socket`.
- If `/run` is not writable for process user, fallback is `state/oa.sock`.
- For delegated `ctl` access, see `deploy/oa-sudoers-example`.

## Local control commands

```bash
python3 oa.py ctl store list
python3 oa.py ctl store refresh
python3 oa.py ctl installed
python3 oa.py ctl store install mqtt
python3 oa.py ctl store install mqtt --ref v1.2.0 --no-enable
python3 oa.py ctl store remove mqtt
python3 oa.py ctl store upgrade
python3 oa.py ctl store upgrade mqtt
python3 oa.py ctl enable archiver
python3 oa.py ctl disable archiver
python3 oa.py ctl reload-config archiver
python3 oa.py ctl hot-reload archiver
python3 oa.py ctl upgrade archiver
```

`reload-config` may be live or restart-required depending on module `diff_config`.
Run `validate-config` before reload in production.

Store behavior:
- `ctl` commands try the control socket first (`/run/oa/oa.sock`).
- If daemon is offline, OA falls back to local execution via the same manager code path.
- Store cache and wheels should be persisted under `/var/lib/oa/store_cache` for systemd deployments.

Socket override:

```bash
python3 oa.py ctl --socket /run/oa/oa.sock status
```

Plugin operations:

```bash
pip install -e examples/plugin_example_archiver
python3 oa.py validate-config --module archiver_plugin
python3 oa.py ctl enable archiver_plugin
```

If plugin loading is required, set:
- `config/oa.json -> modules.sources.archiver_plugin = "plugin"`

Diagnostics commands:

```bash
python3 oa.py diagnostics
python3 oa.py diagnostics --module archiver
python3 oa.py diagnostics --degraded-only
python3 oa.py diagnostics --json
python3 oa.py diagnostics --watch 2
```

Interpretation:
- `health=ok`: module heartbeat and cycle times are healthy.
- `health=degraded`: stale heartbeat or high cycle time.
- `health=error`: recent module error.
- diagnostics output also includes runtime queue metrics for `event_bus` and `services`
  (published/completed/dropped counters, queue size/max size, stopping flag).

Logbook commands:

```bash
python3 oa.py logbook
python3 oa.py logbook --tail 200
python3 oa.py logbook --since-minutes 60
python3 oa.py logbook --module archiver
python3 oa.py logbook --event "module.*"
python3 oa.py logbook --json
```

State tools (no daemon required, local file access):

```bash
python3 oa.py state dump archiver
python3 oa.py state dump archiver --module-only
python3 oa.py state dump archiver --meta-only
python3 oa.py state validate archiver
python3 oa.py state validate archiver --strict
python3 oa.py state validate archiver --fix
```

State command exit codes:
- `0`: valid / success
- `1`: warnings (non-strict validate)
- `2`: errors (or dump read/file errors)

## Logs

- Daemon startup logs include active socket path.
- Module errors are isolated and logged per module.
- Logger names:
  - `oa`
  - `oa.manager`
  - `oa.runtime`
  - `oa.event_bus`
  - `oa.services`
  - `oa.module.<module_id>`
- File logs rotate and retain centrally via `config/oa.json -> logging`.
- For systemd/journald operation, keep `logging.console_enabled=true`.

## Troubleshooting socket

- Module not loading:
  - Check module source setting in `config/oa.json -> modules.sources`.
  - For `local`, verify `modules/<module_id>.py` exists.
  - For `plugin`, verify entry point `oa.modules` is installed.
  - Check import/class or plugin factory signature.
- Config errors:
  - Validate JSON syntax.
  - Verify value ranges from module `load_config`.
- Upgrade not triggered:
  - Ensure `to_version` is newer SemVer than `installed_version`.
- Web server not reachable:
  - Verify `web` is enabled in `config/oa.json`.
  - Verify host/port in `config/web.json`.
- MQTT commands not working:
  - Verify module `mqtt` is enabled.
  - If `paho-mqtt` is missing, module runs stub mode only.
- `ctl` returns `OA daemon not running`:
  - Verify daemon process is active.
  - Check socket file exists in `/run/oa/oa.sock` or `state/oa.sock`.
  - Validate user permissions on socket path.
- `ctl` returns permission denied:
  - Check `control_socket.mode` and `control_socket.group` in `config/oa.json`.
  - Verify your user is in the configured socket group.
  - Re-login after changing group membership.
- Log file grows too fast:
  - Switch to size rotation with `logging.rotation.type = "size"`.
  - Reduce module verbosity via `config/<module_id>.json -> log_level`.
- Module logger level did not change:
  - Run `reload-config <module_id>` after changing `log_level`.
- Reload triggered restart unexpectedly:
  - Check module `diff_config` logic and changed keys.
  - Review `config_reload.reason` in command output.
- Event handlers seem delayed:
  - Check `event_bus.async_publish` and worker/queue settings in `config/oa.json`.
  - Check diagnostics runtime metrics for `event_bus.dropped_total` and queue saturation.
- Service call errors:
  - Confirm service name exists via runtime services list or module load state.
  - Check diagnostics runtime metrics for `services.dropped_total` and `services.failed_total`.
- Module fails to start due to missing dependencies:
  - inspect `status.dependencies.modules.required_missing`
  - inspect `status.dependencies.services.required_missing`
  - check `status.dependencies.policy_applied` (`strict` blocks, `degraded` continues)
  - review `status.dependencies.waited_s` for service wait time
- Health is `degraded`:
  - Check heartbeat freshness and cycle timing diagnostics.
  - Validate module loop is running and calling `heartbeat()`.
- Unexpected startup modules after restart:
  - Check `registry.restore_on_start` in `config/oa.json`.
  - Inspect `state/registry.json` `enabled` flags.
- Deprecation warnings:
  - check logger `oa.deprecation`
  - run `python3 oa.py validate-config --strict` to fail CI on warnings
  - migrate legacy keys/groups shown in warning messages
- Quick runtime facts:
  - `python3 oa.py info` prints OA version, module API version, python version, active config path, and socket path.

## Safe shutdown

`oa.py` always calls `manager.stop_all()` in `finally`, ensuring clean thread stop via event.
