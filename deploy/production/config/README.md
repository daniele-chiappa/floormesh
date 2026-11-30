# The site's configuration

Mounted read-only at `/etc/floormesh` in the FloorMesh container. Put here, and name
in `.env`, the files your site uses (see `docs/deploy.md`):

- `connectors.yaml` (`FLOORMESH_CONNECTORS_FILE`): where the data comes from;
- `shifts.yaml` (`FLOORMESH_SHIFTS_FILE`): shifts and planned stops;
- `energy.yaml` (`FLOORMESH_ENERGY_FILE`): energy indicators and baselines;
- `alarms.yaml` (`FLOORMESH_ALARMS_FILE`): notification channels, escalation, sirens;
- `jwt-issuers.json` (`FLOORMESH_JWT_ISSUERS_FILE`): services whose access tokens sign
  people in, and their public keys if read from a file;
- `mosquitto/passwords`: the accounts of the broker of profile `mqtt`.

Nothing here but this file goes into git.
