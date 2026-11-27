<p align="center"><img src="custom_components/hikvision_alarm/brand/logo@2x.png" alt="Hikvision Alarm Control" height="128"></p>

# Hikvision Alarm Control

[![Validate](https://github.com/tadasburovas/HikvisionAlarmControl/actions/workflows/validate.yml/badge.svg)](https://github.com/tadasburovas/HikvisionAlarmControl/actions/workflows/validate.yml)
[![Open in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=tadasburovas&repository=HikvisionAlarmControl&category=integration)

Home Assistant custom integration that arms and disarms **Hik-Connect push notifications** on a Hikvision NVR, with a single switch.

> Unofficial. Not affiliated with or endorsed by Hikvision. It is separate from the built-in `hikvision` integration, which provides camera events and sensors.

## How it works

Hik-Connect sends push notifications only for events whose linkage has **Notify Surveillance Center** enabled. The integration adds or removes
`<notificationMethod>center</notificationMethod>` on the selected event triggers through ISAPI (`/ISAPI/Event/triggers/<id>`), then reads the NVR back to verify.

- **On** = armed (push notifications are sent), **Off** = disarmed (none are sent).
- The Hik-Connect app itself stays armed all the time; the NVR decides what gets sent.
- Applying a change takes the NVR a few seconds per event, so switching takes about 10 seconds; the switch shows the requested state right away and
  is then verified against the NVR.
- State is read from the NVR every minute, so changes made in the NVR UI show up too.
- If only some of the selected events are armed the switch state is *unknown* (attribute `partial: true`).

Tested on a **Hikvision DS-7608NI-M2/8P** NVR, firmware V5.04.087. Other Hikvision NVRs with the ISAPI event-trigger API should work but are untested.

### What it changes (and what it does not)

- The setup lists **every per-channel event the NVR has** (motion, intrusion, line crossing, tamper, video loss, ...), whether or not that detection is
  actually enabled on the camera. Events that currently notify the surveillance center are preselected; pick only the ones you use.
- Arm/disarm changes **only** the *Notify Surveillance Center* linkage of the selected events. It does **not** enable or disable detection, and it does
  not touch recording, alarm output/siren, buzzer or any other linkage action. Those keep working while disarmed.
- If you select an event whose detection is turned off on the camera, arming adds the linkage but no notifications will come, because the event never fires.

### Good to know

- **Motion events reach Home Assistant only while armed.** The NVR's event stream (`alertStream`, used by e.g. `hikvision_next`) is fed by the same
  *Notify Surveillance Center* linkage, so disarming silences it too. Use another source if you need motion sensors while disarmed.
- The NVR may accept **only SHA-256 digest** authentication (as some NVRs do). This integration implements it (MD5 digest too), which is why plain
  `curl --digest` / `rest_command` do not work against such NVRs.
- The NVR username is **case-sensitive**.

## Configure the NVR

1. **Hik-Connect push must already work.** In the Hik-Connect app / NVR, enable Hik-Connect (platform access) for the NVR and make sure the
   notifications you want currently arrive. The integration only toggles them, it does not set up Hik-Connect.
2. **Enable the events and their linkage.** Under *Configuration → Event* (menu names differ slightly between firmware versions), turn on the
   detection you use on each camera (e.g. motion, intrusion) and tick **Notify Surveillance Center** in its linkage actions. Events that have it
   ticked are the ones this integration arms and disarms.
3. **Allow ISAPI access.** The integration talks to the NVR's ISAPI interface over HTTP(S). If the NVR rejects the connection, check
   *Configuration → Network → Advanced Settings → Integration Protocol* and make sure ISAPI / CGI access is enabled. Digest authentication is
   needed (the default).
4. **Create a dedicated user** (*Configuration → System → User Management*) with the **Remote: Parameters Settings** permission, and use it here.
   The user name is case-sensitive. Give the NVR a fixed IP address or a DHCP reservation so the address does not change.

## Requirements

- Home Assistant 2025.1 or newer, able to reach the NVR over HTTP or HTTPS.
- An NVR user with **Remote: Parameters Settings** (Configuration → System → User Management). Create a dedicated user for this.
  That single permission is enough (verified: reading and changing the event linkage worked with only it). Cameras that are offline on the NVR
  are not returned by the NVR and do not appear in the event list.

## Install

### Home Assistant Marketplace / HACS

[![Open in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=tadasburovas&repository=HikvisionAlarmControl&category=integration)

1. Open HACS, search for **Hikvision Alarm Control** and install it.
   Until it is listed in the default catalog: **Add from link** (custom repository) → `tadasburovas/HikvisionAlarmControl`, type **Integration**.
2. Restart Home Assistant.
3. *Settings → Devices & services → Add integration → Hikvision Alarm Control*.

### Manual

Copy `custom_components/hikvision_alarm` into your `config/custom_components/` folder and restart Home Assistant.

### Setup in short

1. **Put the NVR in the state you want to control:** in the Hik-Connect app / NVR the notifications you normally get must be **armed** (i.e. currently working).
2. Add the integration and enter the NVR host, port and the dedicated user. Tick *Use HTTPS* if you use it (see below).
3. The next screen lists the events that are armed right now, grouped by type with your camera names, e.g.

   - **Intrusion**: all cameras
   - **Motion**: Garage, Driveway, ...

   Just continue, that is the right choice for most setups. Tick *Choose the events myself* only if you want a different set.
4. Done: use `switch.<nvr>_hik_connect_notifications`.

If nothing is armed when you add the integration you get the full list with nothing preselected, so arm the NVR first. Change the events later under
*Configure*.

The integration icon and logo are shown by Home Assistant 2026.3 or newer (local `brand/` images); older versions work normally but show no icon.

### HTTPS

Tick **Use HTTPS** and set the port (usually 443). NVRs normally use a self-signed certificate, which Home Assistant cannot verify, so the setup then
fails with a TLS/certificate error. Untick **Verify SSL certificate** to trust the NVR's certificate anyway; with verification on, the certificate
must be trusted by Home Assistant. Connection settings, credentials and the SSL options can be changed later under *Reconfigure*, and if the NVR
rejects the saved password Home Assistant offers a re-authentication prompt.

## Entities

| Entity | Description |
| --- | --- |
| `switch.<nvr>_hik_connect_notifications` | On = armed. Attributes: `armed_events`, `disarmed_events`, `partial`. |

Turning the switch on or off raises an error (visible in the UI, usable in automations with `continue_on_error`) if any event could not be changed or the read-back
does not match.

## Tools

`tools/live_api_check.py` checks the API client against a real NVR. It reads the address and credentials from `NVR_HOST` / `NVR_USER` / `NVR_PASS` environment variables.
