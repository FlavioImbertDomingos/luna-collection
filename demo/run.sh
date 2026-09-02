#!/bin/sh
# The demo story, in order. Every step is a real playbook you would run against a real appliance.
set -e
step() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }

step "1. Facts: what is on the (mock) appliance?"
ansible-playbook flavioimbertdomingos.luna.facts -e luna_host="$LUNA_HOST" -e luna_validate_certs=false

step "2. Drift report: baseline vs appliance (--check --diff, nothing changes)"
ansible-playbook flavioimbertdomingos.luna.configure -e @demo/hsm-01.yml --check --diff

step "3. Converge: apply the baseline"
ansible-playbook flavioimbertdomingos.luna.configure -e @demo/hsm-01.yml

step "4. Converge again: idempotent, expect changed=0"
ansible-playbook flavioimbertdomingos.luna.configure -e @demo/hsm-01.yml

step "5. HA groups on the client (LunaCM)"
ansible-playbook flavioimbertdomingos.luna.ha -e @demo/client.yml

step "6. Backup verification on the client (LunaCM) -> evidence report"
ansible-playbook flavioimbertdomingos.luna.backup_check -e @demo/client.yml
cat /tmp/luna-backup-report.md

step "7. Break it: REST API down -> modules fall back to LunaSH (watch the WARNING)"
python3 - <<PY
import ssl, urllib.request
urllib.request.urlopen(urllib.request.Request("https://$LUNA_HOST:8443/mock/scenario/rest-down", method="POST"),
                       context=ssl._create_unverified_context()).read()
PY
ansible-playbook flavioimbertdomingos.luna.configure -e @demo/hsm-01.yml
python3 - <<PY
import ssl, urllib.request
urllib.request.urlopen(urllib.request.Request("https://$LUNA_HOST:8443/mock/scenario/healthy", method="POST"),
                       context=ssl._create_unverified_context()).read()
PY

step "Done. The mock keeps running: try  docker compose exec mock-luna python3 lunash.py partition list"
