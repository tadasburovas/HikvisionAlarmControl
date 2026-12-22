<p align="center"><img src="custom_components/hikvision_alarm/brand/logo@2x.png" alt="Hikvision Alarm Control" height="128"></p>

# Hikvision Alarm Control

[![HACS Default](https://img.shields.io/badge/HACS-Default-41BDF5.svg)](https://github.com/hacs/integration)
[![Validate](https://github.com/tadasburovas/HikvisionAlarmControl/actions/workflows/validate.yml/badge.svg)](https://github.com/tadasburovas/HikvisionAlarmControl/actions/workflows/validate.yml)
[![Open in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=tadasburovas&repository=HikvisionAlarmControl&category=integration)

Home Assistant custom integration that arms and disarms **Hik-Connect push notifications** on a Hikvision NVR with a single switch – for example, off while you are home and on when everyone leaves.

> Unofficial. Not affiliated with or endorsed by Hikvision. It is separate from the built-in `hikvision` integration, which provides camera events and sensors.

## Features

- One switch per NVR: **On** = armed (push notifications are sent), **Off** = disarmed (none are sent).
- The Hik-Connect app itself stays armed all the time; the NVR decides what gets sent.
- You choose which events are controlled (motion, intrusion, line crossing, …), grouped by type with your camera names.
- Changes only the *Notify Surveillance Center* linkage – detection, recording, alarm outputs, sirens and buzzers keep working while disarmed.
- Every change is read back from the NVR and verified; failures raise an error you can see in the UI and handle in automations.
- Changes made in the NVR's own UI are picked up automatically.
- Reconfigure, re-authentication and diagnostics download (secrets and camera names redacted).

## Supported devices

| Model | Firmware | Status |
|---|---|---|
| Hikvision DS-7608NI-M2/8P | V5.04.087 | Tested |

Other Hikvision NVRs with the ISAPI event-trigger API should work but are untested. Please open an issue with your model and firmware.

## Requirements

- Home Assistant 2025.1 or newer, able to reach the NVR over HTTP or HTTPS. The integration icon and logo need Home Assistant 2026.3 or newer (older versions work, without an icon).
- Hik-Connect push notifications already working for the NVR.

### Prepare the NVR

1. **Hik-Connect push must already work.** In the Hik-Connect app / NVR, enable Hik-Connect (platform access) for the NVR and make sure the notifications you want currently arrive. The integration only toggles them, it does not set up Hik-Connect.
2. **Enable the events and their linkage.** Under **Configuration → Event** (menu names differ slightly between firmware versions), turn on the detection you use on each camera (e.g. motion, intrusion) and tick **Notify Surveillance Center** in its linkage actions. Events that have it ticked are the ones this integration arms and disarms.
3. **Allow ISAPI access.** If the NVR rejects the connection, check **Configuration → Network → Advanced Settings → Integration Protocol** and make sure ISAPI / CGI access is enabled. Digest authentication is needed (the default).
4. **Create a dedicated user** under **Configuration → System → User Management** with the **Remote: Parameters Settings** permission – that single permission is enough. The user name is case-sensitive.
5. Give the NVR a fixed IP address or a DHCP reservation.

## Installation

### HACS (recommended)

[![Open your Home Assistant instance and open this repository inside HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=tadasburovas&repository=HikvisionAlarmControl&category=integration)

1. Click the button above, or open **HACS** and search for **Hikvision Alarm Control**.
2. Click **Download**.
3. Restart Home Assistant.

### Manual

1. Copy `custom_components/hikvision_alarm` into your `config/custom_components/` folder.
2. Restart Home Assistant.

## Configuration

[![Open your Home Assistant instance and start setting up Hikvision Alarm Control.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=hikvision_alarm)

1. **Arm the NVR first:** the notifications you normally get must be working right now.
2. Click the button above, or go to **Settings → Devices & services → Add integration** and search for **Hikvision Alarm Control**.
3. Fill in the fields:

   | Field | Description |
   |---|---|
   | Host / Port | NVR address and port (usually 80, or 443 with HTTPS) |
   | Use HTTPS | Connect over HTTPS |
   | Verify SSL certificate | Untick for the NVR's usual self-signed certificate |
   | Username / Password | The dedicated NVR user (case-sensitive) |

4. The next screen lists the events that are armed right now, grouped by type with your camera names, e.g. **Intrusion**: all cameras, **Motion**: Garage, Driveway. Just continue – that is the right choice for most setups. Tick **Choose the events myself** only if you want a different set.

If nothing is armed when you add the integration you get the full list with nothing preselected, so arm the NVR first.

### Options

**Settings → Devices & services → Hikvision Alarm Control → Configure** changes which events are controlled.

### Reconfigure and re-authentication

Host, port, credentials and the HTTPS options can be changed with **Reconfigure** (⋮ menu on the integration entry). If the NVR rejects the saved password, Home Assistant asks you to re-authenticate.

## Entities

| Entity | Type | Description | Default |
|---|---|---|---|
| Hik-Connect notifications | switch | On = armed. Attributes: `armed_events`, `disarmed_events`, `missing_events`, `partial` | ✅ |

The entity id is `switch.<nvr>_hik_connect_notifications`. If only some of the selected events are armed, the state is *unknown* and `partial` is `true`. `missing_events` lists selected events the NVR does not report right now, usually because the camera is offline.

## Data updates

- The NVR is polled every minute, so changes made in the NVR UI show up too.
- Applying a change takes the NVR a few seconds per event, so switching takes about 10 seconds. The switch shows the requested state right away and is then verified against the NVR.
- Turning the switch on or off raises an error (visible in the UI, usable with `continue_on_error`) if any event could not be changed or the read-back does not match.

## Examples

Arm when everyone leaves, disarm when someone comes home:

```yaml
automation:
  - alias: "Arm NVR notifications when everyone leaves"
    triggers:
      - trigger: numeric_state
        entity_id: zone.home
        below: 1
    actions:
      - action: switch.turn_on
        target:
          entity_id: switch.home_nvr_hik_connect_notifications
        continue_on_error: true
  - alias: "Disarm NVR notifications when someone comes home"
    triggers:
      - trigger: numeric_state
        entity_id: zone.home
        above: 0
    actions:
      - action: switch.turn_off
        target:
          entity_id: switch.home_nvr_hik_connect_notifications
        continue_on_error: true
```

## Known limitations

- **Motion events reach Home Assistant only while armed.** The NVR's event stream (`alertStream`, used by e.g. `hikvision_next`) is fed by the same *Notify Surveillance Center* linkage, so disarming silences it too. Use another source if you need motion sensors while disarmed.
- The event list contains **every per-channel event the NVR has**, whether or not that detection is enabled on the camera. Arming an event whose detection is off adds the linkage, but no notifications come because the event never fires.
- Cameras that are offline on the NVR are not returned by it and do not appear in the event list. Events you already selected stay selected, but switching reports an error for them until the camera is back.

## Troubleshooting

### TLS / certificate error during setup

NVRs normally use a self-signed certificate. Untick **Verify SSL certificate**, or make the certificate trusted by Home Assistant.

### Cannot connect

Check the host and port, and that ISAPI / CGI access is enabled on the NVR (see [Prepare the NVR](#prepare-the-nvr)).

### Invalid authentication

The user name is case-sensitive, and the user needs the **Remote: Parameters Settings** permission. Plain `curl --digest` or `rest_command` tests may fail even with correct credentials, because some NVRs accept only SHA-256 digest authentication.

### Debug logging

```yaml
logger:
  logs:
    custom_components.hikvision_alarm: debug
```

### Diagnostics

**Settings → Devices & services → Hikvision Alarm Control → ⋮ → Download diagnostics**. The password, user name, host, serial number and NVR name are redacted, and camera names are never included. Attach the file to an [issue](https://github.com/tadasburovas/HikvisionAlarmControl/issues).

## Removing the integration

1. **Settings → Devices & services → Hikvision Alarm Control → ⋮ → Delete**. The NVR keeps its current armed/disarmed state.
2. Remove it in **HACS** (or delete `custom_components/hikvision_alarm`) and restart Home Assistant.

## Technical details

<details>
<summary>How it works</summary>

Hik-Connect sends push notifications only for events whose linkage has **Notify Surveillance Center** enabled. The integration adds or removes `<notificationMethod>center</notificationMethod>` on the selected event triggers through ISAPI (`/ISAPI/Event/triggers/<id>`), then reads the NVR back to verify.

Some NVR firmware offers only SHA-256 digest authentication, which aiohttp and httpx do not support out of the box, so the client implements digest itself (SHA-256 and MD5).

`tools/live_api_check.py` checks the API client against a real NVR (read-only unless `--toggle` is given). It reads the address and credentials from the `NVR_HOST`, `NVR_USER` and `NVR_PASS` environment variables.

</details>

## Changelog

See [GitHub Releases](https://github.com/tadasburovas/HikvisionAlarmControl/releases).

## License

[MIT](LICENSE)
