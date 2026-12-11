# ha-mygekko-node

Home Assistant custom integration `mygekko_node`. Registers the serialx URI
scheme `mygekko-node://` so that a COM port of a myGEKKO NODE opens like any
serial port, and reports the COM ports of each configured NODE to Home
Assistant's list of serial ports. No entities.

## Layout

- `custom_components/mygekko_node/node/`: protocol and client. Imports neither
  Home Assistant nor serialx, so another program (for example an app that
  offers the port as a TCP socket) can reuse it.
- `custom_components/mygekko_node/transport.py`: serialx classes, URL parsing,
  `register()` / `unregister()`.
- `custom_components/mygekko_node/__init__.py`: registers the scheme and the
  serial port scanner when the integration loads; one config entry per NODE.
- `custom_components/mygekko_node/config_flow.py`: asks for the address of a
  NODE and finds its COM ports.
- `tests/captured.py`: messages from a real capture. Tests compare what the
  client sends with these bytes.
- `tests/fake_node.py`: stand-in for a NODE.

## Commands

```bash
.venv/bin/python -m ruff check . && .venv/bin/python -m ruff format --check .
.venv/bin/python -m pytest
```

Pins follow `requirements_test.txt` (Home Assistant via `pytest-homeassistant`,
serialx, ruff, and the packages the `usb` integration imports). Python 3.14.

## Decisions

- 2026-12-10 (owner): This integration is only the translator. Devices behind a
  port (first: Thies Clima Sensor D) get their own integrations that take a
  serial address and know nothing about myGEKKO.
- 2026-12-10 (owner): The translator is a Home Assistant integration that
  registers a serialx URI scheme, not an app (add-on). An app that offers a
  TCP socket comes only when a device needs one, for example Modbus through
  Home Assistant's Modbus integration, or a reader outside Home Assistant.
- 2026-12-10 (owner): Public repository at `github.com/MOBEXGROUP`, installable
  through HACS. Keep site specific addresses and names out of the repository.
- 2026-12-10 (owner): The initial implementation went straight to `main`.
- 2026-12-11 (owner): The integration reports its ports to Home Assistant the
  way ESPHome does (`usb.async_register_serial_port_scanner`), with one config
  entry per NODE. An address typed by hand showed up as "unknown item" in the
  serial port selection and Home Assistant did not see who uses the port.
- 2026-12-11 (owner): The integration finds the COM ports of a NODE itself
  instead of asking the user for their number.
- 2026-12-11 (Claude): Ports are found by opening and closing COM port 1 to
  16, only when a NODE is added or reconfigured. Setting up an entry reads
  the greeting only and touches no port.
- 2026-12-11 (Claude): The address of a port keeps the host of the NODE
  (`mygekko-node://host?com=1`) instead of referring to the config entry, so
  that it also works typed by hand and in YAML. A NODE that gets a new
  address needs its consumers reconfigured.
- 2026-12-11 (Claude): Entries of version 1 (no NODE named) are not migrated;
  they end in a migration error and are removed by hand. The scheme stays
  registered, so ports opened by address keep working.
- 2026-12-10 (Claude): Domain `mygekko_node`, scheme `mygekko-node://`, COM
  ports numbered from 1 as printed on the device, MIT licence.

## Notes

- The NODE gives each byte to the first reader. Never test against a NODE
  whose port a controller is still reading without agreeing on it first.
- `asyncio.StreamWriter.wait_closed()` raises the error of a lost connection
  again. Consumers have to expect an `OSError` there.
- Verified on a real NODE (version 643611): reading COM port 1 at 9600 baud,
  8N1. The `open` call takes the port as an index; that NODE opened index 0
  to 3 and answered -1 from index 4 on. Reading and writing on COM port 2 and
  up is untested.
- A NODE accepts several TCP connections at once, and a port can be opened a
  second time while another connection reads it.
- The `usb` integration does not cancel its rescan timer on shutdown; the
  tests accept that timer (`expected_lingering_timers`).
