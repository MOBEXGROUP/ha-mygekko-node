# myGEKKO Node for Home Assistant

A myGEKKO NODE is a small network device with RS485 ports. A myGEKKO
controller uses it to reach serial devices over the LAN. This integration lets
Home Assistant use those ports directly: the address
`mygekko-node://host?com=1` opens like any other serial port.

The integration is a translator. It has no entities and knows nothing about the
device behind the port. Integrations that read a serial port (for example the
built-in [Raw Serial](https://www.home-assistant.io/integrations/serial)
sensor) take the address in place of a device path such as `/dev/ttyUSB0`.

Community project. myGEKKO and its logo are trademarks of Ekon GmbH.

## How it works

1. Home Assistant opens serial ports through the
   [serialx](https://github.com/puddly/serialx) library.
2. While the integration is set up, it registers the URI scheme
   `mygekko-node://` with serialx.
3. Opening such an address connects to the serial service of the NODE
   (TCP port 6001), opens the COM port and applies baud rate, byte size,
   parity and stop bits.
4. The integration then polls the port ten times per second and hands the
   received bytes to the integration that opened it. Writes go the same way.

## Installation

1. In HACS, add `https://github.com/MOBEXGROUP/ha-mygekko-node` as a custom
   repository of type *Integration*.
2. Install *myGEKKO Node* and restart Home Assistant.
3. Go to *Settings → Devices & services → Add integration* and add
   *myGEKKO Node*. The dialog has no settings.

## Address

```
mygekko-node://<host>[:<tcp port>][?com=<COM port>]
```

| Part | Default | Meaning |
|---|---|---|
| `host` | – | IP address or host name of the NODE |
| `tcp port` | `6001` | Port of the serial service of the NODE |
| `com` | `1` | COM port of the NODE, numbered as printed on the device |

Example with the Raw Serial sensor of Home Assistant:

```yaml
sensor:
  - platform: serial
    name: Weather station telegram
    serial_port: mygekko-node://192.0.2.10?com=1
    baudrate: 9600
```

## One reader per port

The NODE hands every received byte to the first client that reads it. A COM
port therefore serves one reader: either the myGEKKO controller or Home
Assistant. Remove the port from the controller configuration before Home
Assistant opens it.

## Serial settings

| Setting | Values |
|---|---|
| Baud rate | 50 to 1,000,000 (standard rates) |
| Byte size | 5, 6, 7, 8 |
| Parity | none, even, odd |
| Stop bits | 1, 2 |
| Flow control | XON/XOFF, RTS/CTS |

## Protocol

The protocol was derived from a capture of a controller (version 764809)
reading a weather station through a NODE (version 643611) on COM port 1 at
9600 baud, 8N1. The test suite replays that capture byte for byte.

- Both sides start with a 19 byte greeting that carries a version string.
- Each call mirrors a POSIX function: `open`, `tcflush`, `ioctl`, `tcsetattr`,
  `write`, `read`, `close`.
- A message is `00 0b`, a name, a kind (call or reply), typed fields and `01`.
  See [`node/protocol.py`](custom_components/mygekko_node/node/protocol.py).

The client in [`custom_components/mygekko_node/node`](custom_components/mygekko_node/node)
depends on neither Home Assistant nor serialx.

## Development

```bash
python3.14 -m venv .venv
.venv/bin/pip install -r requirements_test.txt
.venv/bin/python -m ruff check .
.venv/bin/python -m ruff format --check .
.venv/bin/python -m pytest
```
