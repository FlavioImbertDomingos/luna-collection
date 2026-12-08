# luna-collection — Ansible for Thales Luna Network HSMs

**`flavioimbertdomingos.luna`**: idempotent Ansible modules for the things an HSM team changes every
week and audits every quarter — partitions, policies, appliance users/roles, NTLS client registration,
HA groups and backup verification. REST API first, LunaSH over SSH as the fallback, LunaCM for the
client side. Ships with a stateful **mock appliance**, so the whole thing runs with `docker compose up`
and no HSM.

<img width="1281" height="715" alt="image" src="https://github.com/user-attachments/assets/925513c5-233d-4477-8389-f92662330388" />


[![CI](https://github.com/FlavioImbertDomingos/luna-collection/actions/workflows/ci.yml/badge.svg)](https://github.com/FlavioImbertDomingos/luna-collection/actions/workflows/ci.yml)
[![License: GPL-3.0-or-later](https://img.shields.io/badge/license-GPL--3.0--or--later-blue.svg)](LICENSE)
![Python](https://img.shields.io/badge/python-3.9%2B-blue)
![ansible-core](https://img.shields.io/badge/ansible--core-%E2%89%A52.15-red)

> Sister projects: [luna-exporter](https://github.com/FlavioImbertDomingos/luna-exporter) (monitoring the same
> appliances), [keycensus](https://github.com/FlavioImbertDomingos/keycensus) (crypto inventory / CBOM),
> [voltage-toolkit](https://github.com/FlavioImbertDomingos/voltage-toolkit) (Voltage SecureData).

---

## Non-techinical explanation

An HSM is a very serious safe for secret keys. Inside the safe are drawers (**partitions**). Each drawer
has rules (**policies**), a list of computers allowed to open it (**clients**), and people who may manage the
safe itself (**appliance users** with **roles**). For safety, two safes can act as one (**HA group**) and you
copy each drawer to a spare safe (**backup**).

Today people configure all of that by typing commands into the safe, one at a time, and write down what they
did in a ticket. This collection lets you *write down what the safe should look like* in one file, and Ansible
makes it so — and tells you if somebody changed something behind your back.

```yaml
luna_partitions:
  - name: payments-tokenization
    size: 4194304
    policies:
      - { id: 22, value: on }     # Allow activation
      - { id: 20, value: 5 }      # Max failed user logins
luna_clients:
  - { name: app-1, hostname: app-1.bank.internal, partitions: [payments-tokenization] }
luna_users:
  - { name: prom-exporter, roles: [monitor] }
```

```
ansible-playbook flavioimbertdomingos.luna.configure -e @hsm-01.yml --check --diff   # what would change?
ansible-playbook flavioimbertdomingos.luna.configure -e @hsm-01.yml                  # make it so
ansible-playbook flavioimbertdomingos.luna.configure -e @hsm-01.yml                  # changed=0
```

## Try it in two minutes (no HSM needed)

```bash
git clone https://github.com/FlavioImbertDomingos/luna-collection.git && cd luna-collection
docker compose up --build
```

You will watch, in order: facts from the mock appliance → a drift report (`--check --diff`) → the baseline
being applied → the same run again with `changed=0` → an HA group converged on the client → a backup
verification with a Markdown evidence report → the REST API being switched off and every module quietly
**falling back to LunaSH** with a warning → a second appliance brought to the same baseline, the two compared
(`cluster_compare`: OK) → a rogue admin user added on one of them and the compare failing with a report.

Afterwards the mock keeps running on <https://localhost:8443> (`admin` / `PASSWORD`, self-signed cert):

```bash
docker compose run --rm ansible ansible-playbook flavioimbertdomingos.luna.facts -e luna_host=mock-luna -e luna_validate_certs=false
docker compose exec mock-luna python3 lunash.py partition list          # the fake LunaSH
docker compose exec mock-luna sh -c 'echo "hagroup listGroups" | python3 lunacm.py'   # the fake LunaCM
curl -sk -X POST https://localhost:8443/mock/scenario/backup-stale      # then run backup_check again and watch it fail
```

## What is in the box

### Modules

| Module | Runs on | What it does |
|--------|---------|--------------|
| `luna_facts` | controller → appliance | HSM identity, storage, partitions (serial, objects), HSM + partition policies, users, NTLS clients |
| `luna_partition` | controller → appliance | create / resize / delete a partition (delete of a non-empty partition needs `force`) |
| `luna_policy` | controller → appliance | set one HSM or partition policy; refuses **destructive** HSM policies unless `allow_destructive` |
| `luna_user` | controller → appliance | appliance users and their exact role set (`admin`, `operator`, `monitor`, `audit`, …) |
| `luna_client` | controller → appliance | NTLS client registration and the exact set of assigned partitions |
| `luna_command` | controller → appliance | raw LunaSH command with the result trailer parsed (escape hatch) |
| `luna_ha_group` | Luna **client** host | HA group label + exact member set (+ HAOnly) via LunaCM |
| `luna_backup_verify` | Luna **client** host | is the backup on the Backup HSM younger than N hours and does it hold every object? |

All appliance modules take the same connection options, support `--check` and `--diff`, and pick the transport:

```
transport: auto     # REST first; on 5xx / unreachable / disabled -> LunaSH over SSH, with a warning
transport: rest     # REST only  (https://hsm:8443, appliance user + password)
transport: lunash   # LunaSH only (ssh admin@hsm "partition list"; key or sshpass)
```

### Roles and playbooks

| | |
|---|---|
| role `luna_baseline` | converge one appliance to `luna_partitions / luna_hsm_policies / luna_users / luna_clients` (+ `_absent` lists) |
| role `luna_backup_audit` | verify every `luna_backups` pair, write `luna-backup-report.md` + `.json`, fail if any is stale/incomplete |
| playbook `facts` | print what is on the appliance |
| playbook `configure` / `audit` | apply the baseline / the same in check mode (a drift report) |
| playbook `ha` | converge `luna_ha_groups` on a client host |
| playbook `backup_check` | run the backup audit on a client host |
| playbook `cluster_compare` | compare every HSM in a group with a reference HSM (firmware, partitions, policies, users, clients, optional object counts), write a Markdown + JSON report, fail on any difference |

### The mock

`mock-luna/` is a small Flask app with the REST API paths a real Luna answers (read side identical to what
[luna-exporter](https://github.com/FlavioImbertDomingos/luna-exporter) scrapes, plus the write side), a fake
LunaSH (`lunash.py`) and a fake LunaCM (`lunacm.py`) that all share one state. Scenarios (`/mock/scenario/…`):
`healthy`, `rest-down`, `backup-stale`, `ntls-down`.

## Real appliances

```yaml
# group_vars/hsm.yml
luna_host: hsm-01.bank.internal
luna_username: ansible                      # an appliance user with the admin role
luna_password: "{{ vault_luna_password }}"  # or lookup('env', 'LUNA_PASSWORD')
luna_ca_path: /etc/ssl/certs/bank-ca.pem    # the cert you installed on the appliance's web server
luna_transport: auto
luna_ssh_key_file: ~/.ssh/luna_admin        # for the LunaSH fallback (register the key on the appliance first)
```

Things the collection deliberately does **not** do, because they need a PED, a human-held password or a
file copy: initialise a partition (Partition SO / CO / CU credentials — LunaCM on the client), set appliance
user passwords (LunaSH prompts interactively), upload client certificates (`scp client.pem admin@hsm:`).
Each module's docs say so where relevant. See [docs/REAL-APPLIANCE.md](docs/REAL-APPLIANCE.md).

## Honesty section

* Built and tested against the **mock**, not a real Luna. REST paths and JSON field names follow the Thales
  *Luna Network HSM REST API Reference*; LunaSH and LunaCM command syntax and output layouts follow the
  *LunaSH / LunaCM Command Reference* for 7.x. Both parsers are deliberately tolerant. The first run against a
  real appliance will most likely need small fixes — please open an issue with the (redacted) output.
* The policy tables in the mock are a subset with ids/names from the 7.x reference; `luna_facts` shows what
  *your* firmware has, and the modules work from that, not from the mock's table.
* Destructive HSM policy changes zeroize the HSM. The module refuses them unless you say `allow_destructive: true`.
  Please read the Thales docs before you do.
* Not affiliated with Thales. "Luna" is a trademark of Thales Group.

## Development

```bash
pip install ansible-core pytest flask requests cryptography ruff
make test        # 20 unit tests: every module, both transports, against the mock
make sanity      # ansible-test sanity
make lint
```

See [CONTRIBUTING.md](CONTRIBUTING.md), [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/FAQ.md](docs/FAQ.md).

## License

GPL-3.0-or-later (Ansible requires it for collection modules). Not affiliated with Thales.
