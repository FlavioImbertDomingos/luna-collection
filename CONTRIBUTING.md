# Contributing

Most valuable: **redacted real output** of `partition list`, `hsm showPolicies`, `partition showPolicies`,
`client show`, `user list`, `hagroup listGroups`, `partition archive list/contents`, and REST responses from your
firmware version. That is what lets the parsers stop being best-effort. Open an issue.

Also welcome: a `luna_backup` module (take the backup, not just verify it), `luna_ntls` (cert regeneration /
service state), STC support, Galaxy publication, integration tests against a real appliance in your lab.

## Dev setup

```bash
git clone https://github.com/FlavioImbertDomingos/luna-collection.git && cd luna-collection
python -m venv .venv && source .venv/bin/activate
pip install ansible-core pytest flask requests cryptography ruff
make test sanity lint
```

Run the mock and a playbook by hand:

```bash
(cd mock-luna && python3 app.py &)
export ANSIBLE_COLLECTIONS_PATH=$PWD LUNA_PASSWORD=PASSWORD LUNA_CO_PASSWORD=co-password \
       MOCK_URL=https://127.0.0.1:8443 LUNA_LUNASH_COMMAND="python3 $PWD/mock-luna/lunash.py" \
       LUNA_LUNACM_COMMAND="python3 $PWD/mock-luna/lunacm.py"
ansible-playbook flavioimbertdomingos.luna.configure -e @demo/hsm-01.yml --check --diff
```

## Rules

- Every module: idempotent, `supports_check_mode`, `diff` when it changes something, `no_log` on secrets,
  doc fragments for shared options, a unit test through `run_module()` for **both** transports.
- Destructive actions are opt-in (`force`, `allow_destructive`) and say so in the docs.
- `ansible-test sanity` clean; ruff for everything outside the collection.
- Never log or return secrets. LunaCM transcripts are scrubbed before they reach a result.
