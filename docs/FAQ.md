# FAQ

**Why both REST and LunaSH?** Many banks keep the REST API disabled (it is off by default on older firmware),
or only enable it on a subset of appliances. LunaSH over SSH is universal. `transport: auto` gives you REST
speed where it exists and a working fallback everywhere else — with a warning so you know which path ran.

**Is it safe to run `configure` against production?** Run it with `--check --diff` first; that is the drift
report. Destructive operations are gated: deleting a partition with objects needs `force: true` per entry,
destructive HSM policies need `luna_allow_destructive_policies: true`. Nothing in the collection zeroizes an HSM
by accident.

**Why does `luna_user` not set passwords?** LunaSH sets the initial password interactively on `user add` and
forces a change at first login; there is no non-interactive path we would want to automate.

**Why do HA groups and backups run somewhere else?** They are client-side concepts: the HA group is a virtual
slot in the client's LunaCM configuration, and a Backup HSM is a USB/network device the client sees as a slot.

**How do I use a jump host for LunaSH?** `lunash_command: "ssh bastion ssh admin@hsm-01"` — the LunaSH command is
appended as one argument.

**Can I use this with Ansible Automation Platform / AWX?** Yes: it is a normal collection; put the appliance
password in a custom credential type and reference it as an env var or extra var.

**Does it work on older Luna (5.x/6.x)?** Untested. LunaSH commands are largely the same; the REST API does not
exist there, so use `transport: lunash`.

**Where is Terraform?** Terraform's model (plan/apply with state) fits infrastructure; HSM configuration is
imperative and inspectable, and most HSM teams already run Ansible. A provider could wrap the same REST calls.
