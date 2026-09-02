# Using a real Luna Network HSM

## Prerequisites on the appliance

1. **An appliance user for Ansible** with the `admin` role (or `monitor` for facts only):
   `lunash:> user add -userName ansible`, `user role add -userName ansible -role admin`, set its password.
2. **REST API enabled** (`lunash:> webserver enable`, default port 8443) with a certificate your controller
   trusts (`webserver certificate …`; pass the CA with `ca_path`). Without it, use `transport: lunash`.
3. **SSH key for the LunaSH fallback** (recommended over `ssh_password`/sshpass):
   `lunash:> sysconf ssh key add …` or `my public key` — see the LunaSH reference for your version.
4. The controller needs network access to 8443 (REST) and 22 (SSH).

## What stays manual, and why

| Step | Why the collection does not do it |
|------|-----------------------------------|
| Initialise the HSM / a partition (SO, CO, CU credentials, cloning domain) | needs the PED or a human-held password; done once from LunaCM |
| Set appliance user passwords | LunaSH prompts interactively and forces a change at first login |
| Copy the client certificate to the appliance before `client register` | `scp client.pem admin@hsm:` — use `ansible.builtin.command` or your PKI workflow |
| Take the backup itself | `partition archive backup` in LunaCM (a `luna_backup` module is a good first contribution) |

`luna_command` runs any other LunaSH command (NTP, syslog forwarding, SNMP, network) with the result trailer parsed.

## Verifying the parsers on your firmware

The parsers were written against the 7.x command references and the mock. On your first run:

```bash
ansible localhost -m flavioimbertdomingos.luna.luna_facts -a "host=hsm-01 password=… transport=lunash ssh_key_file=~/.ssh/luna" -vvv
```

Compare with `partition list`, `hsm showPolicies`, `client list`, `user list` typed by hand. If something is
missing, open an issue with the redacted output — the regexes live in `module_utils/luna.py` and are small.

## HA and backups run on a client

`luna_ha_group` and `luna_backup_verify` execute **on a host with the Luna client software** (`lunacm` at
`/usr/safenet/lunaclient/bin/lunacm` by default). Target that host in the play (`hosts: luna_clients`), not the
appliance. The Crypto Officer password is needed for `partition contents` and `partition archive contents`;
pass it from a vault or `LUNA_CO_PASSWORD`.
