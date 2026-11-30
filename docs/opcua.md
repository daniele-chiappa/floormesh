# OPC UA

OPC UA (IEC 62541) is how most machines made today tell what they do: PLCs, CNCs,
robots, often with a companion specification such as OPC 40001 Machinery. The
`opcua` connector is a client of one server per instance: it keeps a session with it,
with the security the instance asks for
([ADR-0054](adr/0054-opc-ua-in.md)).

```yaml
- id: press-line
  type: opcua
  config:
    endpoint: opc.tcp://10.0.5.20:4840   # the server's endpoint URL
    security: sign_and_encrypt           # by default; or sign, or none
    policy: Basic256Sha256               # by default the strongest the server offers
    trusted:                             # the server certificates accepted, SHA-256
      - 3F:A2:…:9C
    trusted_files: [/etc/floormesh/opcua/trusted/plc-5.der]   # or as files (DER, PEM)
    username: floormesh                  # or a user certificate, or anonymous
    password: env:PRESS_LINE_PASSWORD    # a secret reference
    timeout: 5                           # seconds to connect, and for each request
    devices:                             # each an entity, its nodes its attributes
      - id: PRESS-1
        kind: press
        nodes:
          - { attribute: pieces, node: "nsu=urn:maker:plc;s=Line1.Press1.Pieces" }
        status: { path: Line1/Press1/State, values: { 0: idle, 1: running, 2: fault } }
```

## Security

A session is opened in `sign_and_encrypt` unless the instance says otherwise:
messages are signed and encrypted with a security policy, the strongest of
`Aes256_Sha256_RsaPss`, `Aes128_Sha256_RsaOaep` and `Basic256Sha256` that the server
offers in that mode, or the one named by `policy`. `sign` signs without encrypting.
`none` is for servers that cannot do better: messages are neither signed nor
encrypted, and the instance's log says so each time it connects. The deprecated
policies, `Basic128Rsa15` and `Basic256`, are not offered.

When the server offers no endpoint in the instance's mode and policy, the connection
fails saying what it does offer:

```text
the server offers no endpoint in sign_and_encrypt with Aes256_Sha256_RsaPss; it offers:
none None, sign_and_encrypt Basic256Sha256
```

### Trusting the server

With security, each side must trust the other's certificate. FloorMesh trusts a
server by its certificate's SHA-256 thumbprint, written in `trusted`. Before opening a
session it reads the server's certificate from its endpoints; one not in `trusted`
stops the connection, and nothing more is sent. The instance's health, its log and
**Test connection** say which certificate it was:

```text
the server's certificate is not trusted: SHA-256 3F:A2:…:9C (SHA-1 1B:07:…:E4),
CN=PLC-5,O=Maker, valid until 2031-04-30. If it is the server's, accept it: add it
to `trusted`
```

Check the thumbprint against the one the server's own configuration shows (most show
the SHA-1 one too), then add it: on the Connectors page, **Test connection** shows the
certificate with **Accept this certificate**, which adds it to `trusted` and tries
again. The certificate is checked again at each connection:
a server whose certificate changed is not trusted until its new one is added. A
server's certificate that has ended is trusted all the same, once accepted, and the
log says it has ended.

A site that keeps its trust list as files lists them in `trusted_files` (DER or PEM):
each file's certificate is accepted as its thumbprint in `trusted` would be. The files
are read at each connection; one missing, or not a certificate, accepts nothing. The
demo's `presses` trusts the emulator's certificate this way, from the file the emulator
keeps.

### Trusting FloorMesh

FloorMesh has a certificate of its own as an OPC UA application, which servers must
trust. It is made the first time an instance needs it: RSA 2048, valid five years, its
application URI `urn:floormesh:<host>:<random>`, where the host is
`FLOORMESH_PUBLIC_URL`'s or the server's name.

- It is kept in the database, its private key encrypted with a key derived from
  `FLOORMESH_SECRET_KEY`. Without a database, or without a secret key, it is made
  again at each start, and servers must trust it again each time. Changing the secret
  key has the same effect: the key kept cannot be read, so a new certificate is made,
  and the log says so.
- Download it for the server's administrator, as the DER file most servers import:
  on the Connectors page, in an `opcua` instance's editor (**FloorMesh's certificate**),
  or `GET /api/connectors/opcua/certificate.der`. Its thumbprints, subject, validity and
  PEM: `GET /api/connectors/opcua/certificate`. Anyone signed in may.
- Servers often reject an unknown client and keep its certificate aside, among the
  rejected ones, for their administrator to move among the trusted. Until then the
  connection fails with:

  ```text
  the server refused FloorMesh's certificate (BadCertificateUntrusted): it may not
  trust it yet. Download it from the Connectors page and trust it on the server
  ```
- A month before it ends, each instance's log says so when it connects. Renew it with
  `POST /api/connectors/opcua/certificate/renew` (`connectors:manage`): the `opcua`
  instances start again with the new one, which servers must trust in turn.
- A site that issues certificates from its own authority gives an instance its
  certificate and key as files instead (`certificate_file`, `key_file`, PEM or DER).
  The certificate must hold the application URI among its subject's alternative
  names.

### The user

- Anonymous, when neither of the others is given.
- A name and a password: `username`, and `password` as a secret reference
  ([connectors.md](connectors.md#secrets)).
- A certificate: `user_certificate_file` and `user_key_file`, with security.

A user the server refuses fails the connection with `the server refused the user`,
and the status the server gave.

## Devices and their nodes

Each device is an entity; each of its nodes, an attribute. A node is named by its
NodeId, or by a path of browse names:

```yaml
    sampling: 1s                  # how often the server samples each node, by default
    publishing: 1s                # how often it sends what changed
    devices:
      - id: PRESS-1               # its entity
        kind: press
        attributes: { asset_id: "urn:maker:press:4711" }   # set as they are
        root: nsu=urn:maker:plc;s=Line1.Press1             # where its paths start
        nodes:
          - { attribute: pieces, node: "nsu=urn:maker:plc;s=Line1.Press1.Pieces" }
          - { attribute: temperature, path: Hydraulics/OilTemperature, deadband: 0.5 }
          - { attribute: energy, path: Energy/ActiveEnergy, scale: 0.001 }   # Wh as kWh
          - { attribute: program, path: Program/Name, sampling: 5s }
        status: { path: State, values: { 0: idle, 1: running, 2: fault } }
        floor: A1                 # where it is; or placed by hand (manual_positions)
        at: [24, 8.5]
```

- `node`: a NodeId with its namespace's URI, `nsu=<URI>;s=<name>` (or `i=`, `g=`, `b=`
  identifiers). The index form, `ns=2;s=…`, is taken too, but a server may number its
  namespaces anew when it starts: the URI does not change. The browse dialog of the
  Connectors page writes the URI form.
- `path`: browse names separated by `/`, from the device's `root` (a NodeId), or from
  the Objects folder without one. Each name matches a child's browse name, whatever its
  namespace.
- `scale`: what a number read is multiplied by. `values`: what each value read means,
  for enumerations and states (a value not listed is kept as read).
- `deadband`: a number that changes by less is not sent again (an absolute deadband);
  `sampling`: how often the server samples that node.
- `status`: the node the entity's status is read from, with its `values`. Without
  one, the entity is `ok` while the server is connected.

Values become what attributes hold: numbers, text, booleans, times (ISO 8601), lists,
and structures as objects of their fields; byte strings are left out. A value whose
status is not good (a sensor failed, a device unreachable behind the server) removes
its attribute until a good one comes.

A node that cannot be found (a path that leads nowhere, a namespace the server does not
have, a NodeId it does not know) is told of in the instance's log, and the others are
followed all the same. **Test connection** says how many nodes it found, and why the
first missing one is not there.

### Browsing the server

An `opcua` instance's editor on the Connectors page browses the server with the
instance's security and user, as written (saved or not): **Browse the server** lists
the Objects folder; objects open, variables show their data type and their value now.
Name a device in **Add to device** (one of the instance's, or a new one), and **Add** a
variable to it: a node with its NodeId in the URI form, and an attribute named after
its browse name (`OilTemperature`: `oil_temperature`).

The API does the same, for `connectors:manage` (it has the server connect where the
definition says): `POST /api/connectors/opcua/browse` with `{definition, node}`, the
node's NodeId or none for the Objects folder. It answers the children (at most 500):
their NodeIds, browse and display names, node classes, and the variables' data types,
values and whether FloorMesh's user may write them.

### Subscriptions, or reading every `every`

The instance holds one subscription with all its nodes: the server samples each node,
and every `publishing` sends what changed. FloorMesh gathers what comes and patches
each device once with all of it. With `every`, the nodes are read that often instead,
for servers that do subscriptions badly; a server that refuses subscriptions is read
every 10 seconds, and the log says so.

## Machines, as Machinery has them

A server that follows OPC 40001-1 Machinery lists its machines under `Machines`, at a
NodeId the specification fixes (`nsu=http://opcfoundation.org/UA/Machinery/;i=1001`).
With `machinery`, each machine it lists is an entity, with nothing to map:

```yaml
    machinery:
      kind: machine                 # by default: the example widget `machine`
      prefix: ""                    # before each machine's browse name, in its id
      nodes:                        # more of every machine, by paths from it
        - { attribute: pieces, path: Counters/Pieces }
      positions:                    # where machines are, by browse name; or placed by hand (manual_positions)
        PR-1: { floor: A1, at: [24, 8.5] }
```

`machinery: true` is the same with the defaults.

- Its **id** is its browse name (what an id cannot hold made `-`), after `prefix`.
- Its **nameplate** (`Identification`) is read once a session, as attributes:
  `asset_id` from `ProductInstanceUri`, `manufacturer`, `model`, `serial_number`,
  `year_of_construction`, `product_code`. `asset_id` links the machine to its Asset
  Administration Shell ([aas.md](aas.md)), when the maker gave the shell's asset the
  same id: the entity's window gets its Asset tab with nothing else to configure.
- Its **status** is its `MachineryItemState`: `executing`, `not_executing`,
  `out_of_service`, `not_available`.
- Its **`phase`** attribute is its `MachineryOperationMode`: `processing`, `setup`,
  `maintenance`, `none`.

The states are read from their state machines' `CurrentState`, in the machine's
`MachineryBuildingBlocks` or straight under it; FloorMesh asks for texts in English,
the states' names in the specification. A server without the Machinery namespace is
told of in the instance's log, and its devices are followed all the same. **Test
connection** says how many machines it found.

While the server is connected, each device is heard of every 30 seconds, whether its
values changed or not: a widget's `presence` (ADR-0037) then tells a machine whose
server is gone, not one that does nothing. The example widget `machine` has it (2
minutes), and is exported as an Asset Administration Shell.

## Commands

A widget's action may send a command to a device ([connectors.md](connectors.md#commands),
[ADR-0025](adr/0025-places-and-shop-floor-devices.md)). An `opcua` instance carries out
only the commands it declares, by name, on a device or on every machine (`machinery`):
a method called, or a variable written. Anything else is refused, whatever the action
asks.

```yaml
    devices:
      - id: PRESS-1
        root: nsu=urn:maker:plc;s=Line1.Press1
        commands:
          - { name: reset, method: ResetCounters }                 # a method of the root
          - { name: load, method: Program/Load, args: [program] }  # `Load` of `Program`
          - { name: target, write: Order/Target, value: pieces }   # a variable written
    machinery:
      commands:
        - { name: reset, method: ResetCounters }    # paths from each machine
```

- `method`: the method's path from the device's root (or the machine): its last name
  is the method, what comes before it the object it is called on. `args`: the action's
  arguments the method takes, in its order.
- `write`: the variable's path; `value`: the action's argument written into it
  (`value` by default).
- Arguments and values take the data types the server declares for them (an integer
  from `12.0`, text from a number).
- `timeout`: seconds before the command is `timed_out` (10).

The outcome is `done` (with what the method gave back, if anything), `refused` (a
command not declared, a server not connected, a node not found, or the server's status:
`BadNotWritable`, `BadUserAccessDenied`…) or `timed_out`. Writing needs the server to let
FloorMesh's user write: browsing says which variables it may.

The example widget `machine` has an action, **Reset the counters**, sending `reset`.

## Connections

A connection lost (the server stopped, the network down) ends the session. The
connector starts again with the backoff of every inbound connector, a second at first
and twice as long each time up to 30 seconds: a new session, its server's certificate
checked again, its nodes found and subscribed to again. The health is `error`
meanwhile, with the reason; the devices' entities go offline as their widget's presence
says ([ADR-0037](adr/0037-presence.md)).

**Test connection** opens a session as the instance would and reads the server's
status: its product, version and state, and the security used; and how many of the
devices' nodes it found.

## How much an instance follows

`scripts/bench/opcua.py` serves 100 machines of 20 variables each from a server of its
own process, all written every second, and follows them with an instance: 2,000 values
a second, by subscription, received all, one patch a machine a second, under a second
from the server's write to the patch, for a few hundredths of a core
([performance.md](performance.md#2026-10-11-opc-ua-2000-values-a-second)).

## The emulator

`floormesh emulate opcua FILE` serves machines over OPC UA as a server following OPC
40001-1 Machinery does (the development stack's `opcua-emulator`, with the demo's
presses, at `opc.tcp://opcua-emulator:4840/floormesh/`):

- under `Machines`, at its standard NodeId (`nsu=http://opcfoundation.org/UA/Machinery/;i=1001`),
  each machine with its `Identification` (`Manufacturer`, `Model`, `SerialNumber`,
  `ProductInstanceUri`, `YearOfConstruction`), and in its `MachineryBuildingBlocks`
  its `MachineryItemState` and `MachineryOperationMode`, whose `CurrentState` names the
  state (`Executing`, `NotExecuting`, `OutOfService`; `Processing`, `Setup`, `None`)
  and whose `Id` is the state's node;
- in the emulator's namespace, `urn:floormesh:emulator`, each machine's counters
  (`Pieces`, `Scrap`, at `nsu=urn:floormesh:emulator;s=<machine>.Pieces`), its
  `Program` (which a client may write), the `IdealCycle` its program says (in seconds:
  `ideal`, or `cycle`), the `StopReason` of a stop, and a method, `ResetCounters`.

What a machine does follows the site's shifts: it does not execute out of shifts and in
planned stops; in a shift it is set up first (`setup`, the reason `setup`), then makes
a piece every `cycle` or so, `scrap` of them scrapped, but for the stops nobody planned:
`stops` an hour of work, `stop_for` or so each, for `material`, `tooling`, `quality`
(not executing) or a `breakdown` (out of service), the first the most often. What happens is drawn from `seed`: the
same file does the same.

```yaml
port: 4840
path: /floormesh/
shifts: ../shifts.yaml           # relative to this file
security: [none, sign_and_encrypt]   # the endpoints offered
users: { floormesh: floormesh-dev-only }   # anonymous is welcome too
pki: .opcua-pki                  # its certificate, made once and kept; at each start without
seed: 14
machines:
  - id: PR-1                     # its browse name
    manufacturer: Demo Machine Works
    model: PR-250 hydraulic press
    serial: PR2-0201
    product_instance_uri: urn:floormesh:demo:asset:pr250-0201
    year: 2023
    program: P-4410
    cycle: 18s
    ideal: 16s                   # its IdealCycle: a little slower than its program
    scrap: 0.015
    setup: 10m
    stops: 1.5
    stop_for: 4m
```

The emulator trusts every client, and its certificate is kept in `pki`: accept it once
in an instance (its thumbprint), and it stays the same across the emulator's restarts.

The demo plant reads them in its `presses` instance (`examples/sites/demo-plant/connectors.yaml`):
three presses in the assembly hall, by Machinery, with their counters, the reason they
stop for and their ideal cycle (`nodes`), and their OEE ([oee.md](oee.md)) as the
example widget `machine` has it.
