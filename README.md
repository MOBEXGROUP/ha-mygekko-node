# myGEKKO Node for Home Assistant

A myGEKKO NODE is a small network device with RS485 ports. A myGEKKO
controller uses it to reach serial devices over the LAN. This integration lets
Home Assistant use those ports directly.

The integration is a translator. It has no entities and knows nothing about the
device behind a port. Each NODE is added once; its COM ports then appear
wherever an integration asks for a serial port, next to the local ports and
USB adapters of Home Assistant.

Community project. myGEKKO and its logo are trademarks of Ekon GmbH.

## How it works

1. Home Assistant opens serial ports through the
   [serialx](https://github.com/puddly/serialx) library.
2. The integration registers the URI scheme `mygekko-node://` with serialx.
3. For each NODE that is set up, the integration reports the COM ports to
   Home Assistant, the same way ESPHome reports its serial proxies. Home
   Assistant lists them in the serial port selection and knows which
   integration uses which port.
4. Opening a port connects to the serial service of the NODE (TCP port 6001),
   opens the COM port and applies baud rate, byte size, parity and stop bits.
5. The integration then polls the port ten times per second and hands the
   received bytes to the integration that opened it. Writes go the same way.

## Installation

1. In HACS, add `https://github.com/MOBEXGROUP/ha-mygekko-node` as a custom
   repository of type *Integration*.
2. Install *myGEKKO Node* and restart Home Assistant.
3. Go to *Settings → Devices & services → Add integration*, choose
   *myGEKKO Node* and enter the address of the NODE.
4. Set up the integration of the device behind the port and pick the port,
   for example *NODE 192.0.2.10 COM 1*, from its list of serial ports.

| Field | Default | Meaning |
|---|---|---|
| Host | – | IP address or host name of the NODE |
| TCP port | `6001` | Port of the serial service of the NODE |

## Finding the COM ports

A NODE has no call that lists its ports. When a NODE is added or
reconfigured, the integration opens COM port 1 to 16 one after the other and
closes each again at once. The ports that open are the ports of the NODE.

- Nothing is read or written and the settings of the ports stay as they are.
  A controller that reads a port at that moment loses no data.
- *Reconfigure* on the entry of the NODE changes its address and looks for
  the ports again.
- The NODE appears as a device with its firmware version.

## Address

Every port has an address. It is what Home Assistant stores when a port is
picked from the list, and it can be entered by hand where a configuration
takes a device path such as `/dev/ttyUSB0`:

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
A NODE of that version opened COM port 1 to 4 and refused COM port 5 and up.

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
