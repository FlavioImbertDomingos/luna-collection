# Security

## Reporting
Email the maintainer (address on the GitHub profile); please do not open public issues for vulnerabilities.

## What this touches
Appliance admin credentials, SSH access to HSM appliances and Crypto Officer passwords. The modules can create
and delete partitions and change policies — including, when explicitly allowed, destructive ones.

## What the project does
- Secrets only via `no_log` parameters, vault or env lookups; LunaCM transcripts are scrubbed of passwords.
- TLS verification on by default; `validate_certs: false` is documented as lab-only.
- Destructive operations gated behind explicit flags; check mode never issues a write.
- No dependencies beyond ansible-core in the collection (module_utils are stdlib + `ansible.module_utils`).

## What you should do
- A dedicated appliance user for Ansible; `monitor` role where facts are all you need.
- Run `--check --diff` in CI on every change to the baseline; apply from a controlled pipeline.
- Keep the mock and demo credentials in the demo. Never point the demo vars at a real appliance.
