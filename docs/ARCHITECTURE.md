# Architecture

```
 controller / jump host                          Luna Network HSM appliance
 ┌──────────────────────────────┐   REST 8443    ┌──────────────────────────┐
 │ luna_facts / luna_partition  │ ─────────────► │ /auth/session            │
 │ luna_policy / luna_user      │  (cookie)      │ /api/lunasa/hsms/{id}/… │
 │ luna_client / luna_command   │                │ /api/lunasa/ntls/clients │
 │                              │   SSH 22       │ /api/users               │
 │  module_utils/luna.py        │ ─────────────► │ lunash:> partition list  │
 │   RestBackend ── fallback ──►│  LunashBackend │                          │
 └──────────────────────────────┘                └──────────────────────────┘

 Luna client host (has the Luna client software)
 ┌──────────────────────────────┐   stdin        ┌──────────────────────────┐
 │ luna_ha_group                │ ─────────────► │ lunacm                   │──► slots, HA groups
 │ luna_backup_verify           │                │  (one command per line)  │──► Backup HSM (G5/G7)
 │  module_utils/lunacm.py      │                └──────────────────────────┘
 └──────────────────────────────┘
```

## One interface, two backends

`module_utils/luna.py` defines the tiny interface every appliance module needs
(`hsm_info`, `list_partitions`, `create/delete/resize_partition`, `get/set_policy`, `list/add/delete_user`,
`set_user_roles`, `list_clients`, `register/delete_client`, `assign/revoke_partition`) and implements it twice:

* **RestBackend** — `POST /auth/session` with Basic auth, then the session cookie. Discovers the HSM id from
  `/api/lunasa/hsms`. Everything is `ansible.module_utils.urls.open_url`, so `validate_certs` / `ca_path` behave
  like `uri`.
* **LunashBackend** — runs `ssh … admin@host "<command>"` (or whatever `lunash_command` says) and parses the
  text. Every LunaSH command ends with `Command Result : N (…)`; non-zero fails the task with the output.

`get_backend()` implements `transport: auto`: REST login; on failure LunaSH login (`hsm show`); the chosen
backend's name goes to `result.transport`, and a fallback adds `fallback_reason` + a warning.

## Idempotency model

Every module reads the current state, computes the desired state, and only issues the commands that close the
gap. Check mode returns the same `changed` / `diff` without issuing them. Sets (roles, partitions of a client,
HA members) are *exact*: what you do not list is removed.

## The mock

`mock-luna/app.py` keeps one JSON-able `STATE` (partitions, policies, users, clients, plus a "client" world with
slots, HA groups and backups). The REST handlers mutate it; `lunash.py` and `lunacm.py` fetch it through
`GET /mock/state`, mutate, and `PUT` it back — so a partition created over REST shows up in `partition list`
and vice versa. Scenarios flip behaviour (`rest-down` → 503) or data (`backup-stale`).

## Tests

`tests/unit` runs each module as a subprocess with `ANSIBLE_MODULE_ARGS` (exactly like Ansible does), against a
fresh mock per test, parametrised over both transports. `ansible-test sanity` covers docs, argspec, pep8,
validate-modules. CI also runs the playbooks against the mock and the docker-compose demo.
