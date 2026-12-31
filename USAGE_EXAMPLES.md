# Path Usage Examples

These examples show how to choose the paths that the PANTHER-Ivy tester uses. In a service's `environment` block, a path can hold `$NAME` for another variable of the service: `$PROTOCOL_PATH/my_file.txt` lies in the standard model's folder. Under Shadow, `$NAME` must be one of the variables that `config_schema.py` lists before this one. There is no other template syntax: a form such as `<$homepath>/data` is not replaced by your home folder.

## The Attack Model's Folder

The tester uses the standard model of a protocol, in the container's folder `/opt/panther_ivy/protocol-testing/<protocol>`. With `use_system_models: true`, PANTHER mounts and compiles the attack model's copy of QUIC or MiniP instead, `/opt/panther_ivy/protocol-testing/apt/apt_protocols/<protocol>`. This does not work at present, so leave the setting at `false`: the copy includes files from other folders, which PANTHER does not copy, so `quic_server_test_stream` and nearly every other test of it stop at the compile step (`module .../apt_packet.ivy not found`).

## Use Models from Another Folder

PANTHER takes the model's folder from your PANTHER-Ivy checkout: Docker Compose mounts it into the container, and Shadow and Localhost copy it into the test's image. To take one from another place, name the folder that holds `quic/`, `bgp/` and the others before you start PANTHER:

```bash
export PANTHER_IVY_LOCAL_BASE_PATH="/path/to/protocol-testing"
```

## Change the Path of One File

The tester's program gets the paths of some files from environment variables. `DEFAULT_ENVIRONMENT_VARIABLES` in `config_schema.py` lists them with their defaults. The service's `environment` block replaces the path of one; no program reads `ZRTT_SSLKEYLOGFILE` or `PANTHER_IVY_TICKET_PATH`. This example keeps the address token that a QUIC server sends with the logs of the run:

```yaml
services:
  ivy_client:
    environment:
      NEW_TOKEN_FILE: "/app/logs/artifacts/last_new_token.txt"
```

The path is one in the container. Setting `NEW_TOKEN_FILE` in your shell has no effect. The tester also reads its stored token from this file, so with this setting a run does not start with the token that is kept in the model's folder.
