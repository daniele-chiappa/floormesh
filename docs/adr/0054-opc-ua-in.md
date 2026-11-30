# 0054. OPC UA in: a client connector, FloorMesh's certificate kept by the server, servers trusted by their certificate

- **Status:** accepted
- **Date:** 2026-10-11

## Context

Machines made today speak OPC UA (IEC 62541): PLCs, CNCs, robots, often with a
companion specification, of which OPC 40001 Machinery is the base of many (umati).
Incentives for Industrie 4.0 machines in Italy ask for them to be interconnected with
the plant's systems. FloorMesh reads MQTT, Modbus, VDA 5050, omlox, webhooks and AAS
repositories, not OPC UA.

An OPC UA client opens a secure channel with a server. Each side is an application with
a certificate of its own, and each must trust the other's: usually an administrator
puts it in a list. Messages are signed, or signed and encrypted, by a security policy.
The user is anonymous, a name and a password, or a certificate. Values are read, or
subscribed to: the server samples them and sends their changes. Methods are called on
objects. Nodes are found by browsing the server's address space and named by NodeIds,
whose namespace index may change from one start of the server to the next, where the
namespace's URI does not.

The one mature OPC UA library in Python is asyncua (FreeOpcUa), under
LGPL-3.0-or-later. FloorMesh is Apache-2.0, and a release checks that what it ships
goes with that (`scripts/licences.py`): permissive licences, and MPL-2.0 kept to its
own files.

## Decision

**A connector of its own, `opcua`, a client.** An instance is one server.

- **Security**: the instance's endpoint is reached in `sign_and_encrypt` by default,
  with the strongest current policy the server offers (`Aes256_Sha256_RsaPss`,
  `Aes128_Sha256_RsaOaep`, `Basic256Sha256`) unless the instance names one; `sign` when
  written. No security (`none`) only when written, and the instance's log says so at
  each connection. The deprecated policies (`Basic128Rsa15`, `Basic256`) are refused.
- **Users**: anonymous, a name and a password (a secret reference, ADR-0032), or a
  certificate and its key (files).
- **FloorMesh's certificate**, as an OPC UA application:
  - made by the server the first time an instance needs it: RSA 2048, valid five
    years, its application URI `urn:floormesh:<host>:<random>`;
  - kept in the database, its private key encrypted (AES-GCM) with a key derived from
    `FLOORMESH_SECRET_KEY`. Without a database, or without a secret key (a random one
    at each start), it is made again at each start, and servers must trust it again;
  - administrators download it, to have the servers trust it, and renew it; the
    connectors' health warns a month before it ends;
  - a site that issues certificates of its own gives an instance its certificate and
    key as files instead.
- **A server is trusted by its certificate**: the instance lists the SHA-256
  thumbprints it accepts (`trusted`).
  - Before a session, the server's certificate is read from its endpoints. One not on
    the list stops the connection, and the health and the probe give its thumbprint,
    subject and validity, for an administrator to accept it (on the Connectors page,
    at a click).
  - It is checked again at each connection: a server whose certificate changed is not
    trusted on its own. With `none` there is nothing to trust.
- **Connections**: a connection lost is made again with every connector's backoff (1
  to 30 seconds), session and subscriptions anew. The instance's entities go offline as
  their widget's presence says (ADR-0037).
- **Values by subscription.**
  - Devices are entities. Each maps nodes to attributes (and its status), with a scale
    and a table of enumerations.
  - A node is named by its NodeId with its namespace's URI (`nsu=…;s=…`), or by a path
    of browse names from a node of the device.
  - The server samples each node (`sampling`, an absolute `deadband` for numbers) and
    sends its changes, which are patched in. A server that refuses subscriptions is
    read every `every`.
- **Machinery** (OPC 40001-1): with `machinery: true`, the machines under the server's
  `Machines` folder are entities of their own.
  - Their identification needs no mapping: `ProductInstanceUri` becomes `asset_id`,
    which links the machine to its Asset Administration Shell (ADR-0049); also the
    manufacturer, the model and the serial number.
  - So do their states: `MachineryItemState` gives the status, `MachineryOperationMode`
    the phase.
- **Browsing**: administrators (`connectors:manage`) browse a server's address space
  through the API, with the instance's security; the Connectors page picks nodes from
  it.
- **Commands** (ADR-0025): an instance declares, each by name, the methods it may call
  and the variables it may write; a widget's action names one. Nothing else is called
  or written.
- **The library is asyncua.** LGPL-3.0-or-later joins the licences a release may ship:
  a library imported as it is, its source in the image, which whoever runs the image
  may replace. FloorMesh's own code stays Apache-2.0.

## Alternatives considered

- **Trust on first use**: the first certificate a server shows is trusted. Easier, but
  a man in the middle at the first connection is trusted for good. A list kept by an
  administrator is what OPC UA servers and clients do.
- **The certificate in a directory** (the PKI folders OPC UA tools keep): the server
  has no volume of its own in production, and one more volume to back up apart from the
  database.
- **The private key in the database as it is**: whoever reads a backup could pose as
  FloorMesh to the plant's machines, and call their methods.
- **A gateway in front** (OPC UA to MQTT, read by `mqtt-generic`): another service to
  run and configure, and the machines' model (Machinery) lost in the gateway's topics.
- **open62541 (MPL-2.0) through Python bindings**: none mature.
- **OPC UA as a plugin package of its own**, out of the image: the licence check stays
  as it was, at the cost of an image without OPC UA, or a second image.

## Consequences

- Two steps before the first value: an administrator accepts the server's
  certificate, and the server's administrator trusts FloorMesh's. The health and the
  probe say which one is missing.
- Changing `FLOORMESH_SECRET_KEY` makes the stored key unreadable: a new certificate is
  made, said in the log, and servers must trust it again.
- asyncua's speed decides how many values an instance can follow: measured, in
  [performance.md](../performance.md).
- NodeIds written with their namespace's URI survive a server that numbers its
  namespaces anew.
