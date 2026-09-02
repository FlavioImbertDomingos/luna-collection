# flavioimbertdomingos.luna

Idempotent Ansible modules for Thales Luna Network HSMs. Full documentation, the mock appliance and the
docker-compose demo live in the repository: <https://github.com/FlavioImbertDomingos/luna-collection>.

## Install

```bash
ansible-galaxy collection install git+https://github.com/FlavioImbertDomingos/luna-collection.git#/ansible_collections/flavioimbertdomingos/luna
# or from a checkout:
cd luna-collection/ansible_collections/flavioimbertdomingos/luna && ansible-galaxy collection build && ansible-galaxy collection install flavioimbertdomingos-luna-*.tar.gz
```

## Modules

| Module | Purpose |
|--------|---------|
| `luna_facts` | HSM, partitions, policies, users, NTLS clients as `ansible_facts.luna` |
| `luna_partition` | partition present/absent/resized |
| `luna_policy` | one HSM or partition policy (destructive guard) |
| `luna_user` | appliance user + exact role set |
| `luna_client` | NTLS client + exact partition set |
| `luna_command` | raw LunaSH (escape hatch) |
| `luna_ha_group` | HA group membership on a client (LunaCM) |
| `luna_backup_verify` | backup freshness + completeness on a client (LunaCM) |

`ansible-doc flavioimbertdomingos.luna.luna_policy` for every option.

## Roles

`luna_baseline` (converge an appliance to declared vars) and `luna_backup_audit` (verify backups, write an
evidence report). Playbooks: `facts`, `configure`, `audit`, `ha`, `backup_check`.

## Connection

```yaml
- flavioimbertdomingos.luna.luna_partition:
    host: hsm-01.bank.internal
    password: "{{ vault_luna_password }}"
    ca_path: /etc/ssl/certs/bank-ca.pem
    transport: auto                 # rest -> lunash fallback
    ssh_key_file: ~/.ssh/luna_admin
    name: payments-tokenization
  delegate_to: localhost
```

Use `module_defaults: group/flavioimbertdomingos.luna.luna:` to set the connection once per play.

## License

GPL-3.0-or-later (see `COPYING`). Not affiliated with Thales; "Luna" is a trademark of Thales Group.
