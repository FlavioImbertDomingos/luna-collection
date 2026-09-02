# Changelog

## [0.1.0] - 2026-09-02

### Added
- Modules: `luna_facts`, `luna_partition`, `luna_policy`, `luna_user`, `luna_client`, `luna_command` (appliance;
  REST with LunaSH fallback), `luna_ha_group`, `luna_backup_verify` (client; LunaCM).
- Roles `luna_baseline` (declared partitions/policies/users/clients, exact sets, check/diff) and `luna_backup_audit`
  (evidence report, fail on stale/incomplete). Playbooks `facts`, `configure`, `audit`, `ha`, `backup_check`.
- Stateful mock appliance (REST + fake LunaSH + fake LunaCM sharing one state, scenarios) and a docker-compose demo.
- 20 unit tests over both transports, ansible-test sanity, CI with playbook and compose smoke tests.
