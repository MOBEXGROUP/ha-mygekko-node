# ha-mygekko-node

Home Assistant custom integration `mygekko_node`. Registers the serialx URI
scheme `mygekko-node://` so that a COM port of a myGEKKO NODE opens like any
serial port. No entities.

## Layout

- `custom_components/mygekko_node/node/`: protocol and client. Imports neither
  Home Assistant nor serialx, so another program (for example an app that
  offers the port as a TCP socket) can reuse it.
- `custom_components/mygekko_node/transport.py`: serialx classes, URL parsing,
  `register()` / `unregister()`.
- `custom_components/mygekko_node/__init__.py`, `config_flow.py`: load the
  scheme with the single config entry.
- `tests/captured.py`: messages from a real capture. Tests compare what the
  client sends with these bytes.
- `tests/fake_node.py`: stand-in for a NODE.

## Commands

```bash
.venv/bin/python -m ruff check . && .venv/bin/python -m ruff format --check .
.venv/bin/python -m pytest
```

Pins follow `requirements_test.txt` (Home Assistant via `pytest-homeassistant`,
serialx, ruff). Python 3.14.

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
- 2026-12-10 (Claude): Domain `mygekko_node`, scheme `mygekko-node://`, COM
  ports numbered from 1 as printed on the device, MIT licence.

## Notes

- The NODE gives each byte to the first reader. Never test against a NODE
  whose port a controller is still reading without agreeing on it first.
- `asyncio.StreamWriter.wait_closed()` raises the error of a lost connection
  again. Consumers have to expect an `OSError` there.
- Verified by capture only: COM port 1, 9600 baud, 8N1. The `open` call takes
  the port as an index; index 0 for COM port 1 is from the capture, higher
  ports follow by assumption.
