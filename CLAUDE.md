# Hikvision Alarm Control — Home Assistant custom integration

Domain `hikvision_alarm` · `local_polling` · username/password (digest) · repo `tadasburovas/HikvisionAlarmControl`.
Arms/disarms Hik-Connect push notifications on a Hikvision NVR by adding/removing `<notificationMethod>center</notificationMethod>` in event linkages over ISAPI.

## Layout
- `custom_components/hikvision_alarm/api.py` – ISAPI client, own SHA-256/MD5 digest auth, XML editing; errors `HikNvrError` / `HikAuthError` / `HikPermissionError`
- `__init__.py` – `NvrCoordinator` (polls selected triggers; skips polling while `client.writing`), `client_from_data`, `selected_triggers` (options override data)
- `switch.py` – one arm switch per entry · `diagnostics.py`
- `config_flow.py` – user → review → triggers, reconfigure, reauth, options (trigger selection)
- `tests/fake_nvr.py` – in-memory NVR speaking ISAPI + digest; tests run the real client against it
- `tools/live_api_check.py` (real NVR, read-only unless `--toggle`), `tools/make_brand.py`
- Runtime objects in `hass.data[DOMAIN][entry_id]` (legacy; template uses `entry.runtime_data`).

## Rules
- Auth/permission errors → `ConfigEntryAuthFailed` (reauth); other NVR errors → `UpdateFailed`.
- Keep the fake NVR faithful: when the real NVR shows new behaviour, capture it with `tools/live_api_check.py` and teach `fake_nvr.py` first, then fix.
- Never toggle a real NVR from tools/agents without the user's explicit go-ahead.
- unique_id = NVR serial; never change entity unique_ids.
- strings.json = translations/en.json, plus lt.json complete.
- New code follows the kit conventions; refactor existing code only when asked.
- Releases via `/ha-release`; never move a pushed tag. README and release notes follow `/ha-docs`, English only; talk to the user in Lithuanian.

## Verify
`python scripts/check.py --tests` (works on Windows via `scripts/winshim`). CI: hassfest, HACS, ruff, pytest.
