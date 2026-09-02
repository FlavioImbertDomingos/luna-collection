#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright (c) 2026 Flavio Domingos
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import absolute_import, division, print_function

__metaclass__ = type

DOCUMENTATION = r"""
---
module: luna_backup_verify
short_description: Verify that a partition backup on a Luna Backup HSM is fresh and complete
version_added: "0.1.0"
description:
  - The audit question "when did we last back up the tokenization keys, and did it actually capture everything?"
    answered as a task. Runs on a client that sees both the source partition and the Backup HSM (G5/G7) as slots.
  - Reads the backup partition (C(partition archive list/contents)), compares its object count with the source
    partition (C(partition contents)) and its timestamp with I(max_age_hours).
  - Read-only; never changes anything. Fails (by default) when the backup is missing, stale or incomplete,
    so the play stops -- set I(fail_on_problem=false) to just report.
extends_documentation_fragment:
  - flavioimbertdomingos.luna.luna.lunacm
options:
  source_slot:
    description: Slot id of the source partition on this client.
    type: int
    required: true
  backup_slot:
    description: Slot id of the Backup HSM.
    type: int
    required: true
  backup_partition:
    description: Name of the backup partition on the Backup HSM (defaults to the source partition label).
    type: str
  password:
    description: Crypto Officer password (used for both the source and the backup partition).
    type: str
    required: true
  max_age_hours:
    description: Oldest acceptable backup.
    type: float
    default: 24
  fail_on_problem:
    description: Fail the task when the backup is missing, stale or incomplete.
    type: bool
    default: true
author:
  - Flavio Domingos (@FlavioImbertDomingos)
"""

EXAMPLES = r"""
- name: Nightly backup of the tokenization partition must be < 24h old and complete
  flavioimbertdomingos.luna.luna_backup_verify:
    source_slot: 0
    backup_slot: 3
    password: "{{ lookup('env', 'LUNA_CO_PASSWORD') }}"
    max_age_hours: 24
  register: bk

- name: Feed it to your evidence store
  ansible.builtin.copy:
    content: "{{ bk.verification | to_nice_json }}"
    dest: /var/lib/hsm-evidence/backup-{{ ansible_date_time.date }}.json
"""

RETURN = r"""
verification:
  description: What was compared.
  type: dict
  returned: always
  contains:
    ok:
      description: True when the backup exists, is younger than max_age_hours and has the same object count.
      type: bool
    source:
      description: Source partition label, serial and object count.
      type: dict
    backup:
      description: Backup partition name, source serial, object count, timestamp.
      type: dict
    age_hours:
      description: Age of the backup.
      type: float
    problems:
      description: Human-readable list of what is wrong (empty when ok).
      type: list
"""

import datetime

from ansible.module_utils.basic import AnsibleModule
from ansible_collections.flavioimbertdomingos.luna.plugins.module_utils.lunacm import (
    LUNACM_ARG_SPEC,
    Lunacm,
    LunacmError,
    kv,
    parse_int,
    parse_slots,
)


def parse_ts(value):
    for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%a %b %d %H:%M:%S %Y"):
        try:
            return datetime.datetime.strptime(value, fmt)
        except (ValueError, TypeError):
            continue
    return None


def main():
    spec = dict(LUNACM_ARG_SPEC)
    spec.update(
        source_slot=dict(type="int", required=True),
        backup_slot=dict(type="int", required=True),
        backup_partition=dict(type="str"),
        password=dict(type="str", required=True, no_log=True),
        max_age_hours=dict(type="float", default=24),
        fail_on_problem=dict(type="bool", default=True),
    )
    module = AnsibleModule(argument_spec=spec, supports_check_mode=True)
    p = module.params
    pw = p["password"]
    cm = Lunacm(module)
    problems = []
    try:
        slots = parse_slots(cm.run_ok(["slot list"])[0][1])
        src = slots.get(str(p["source_slot"]))
        if not src:
            module.fail_json(msg="source slot %s not present on this client (slots: %s)" % (p["source_slot"], ", ".join(slots)))
        bk_name = p["backup_partition"] or src["label"]
        res = cm.run(
            ["slot set -slot %d" % p["source_slot"], "role login -name co -password %s" % pw, "partition contents",
             "role logout", "partition archive contents -slot %d -partition %s -password %s" % (p["backup_slot"], bk_name, pw)],
            secrets=[pw],
        )
        for cmd, text, ok, status in res[:3]:
            if not ok:
                module.fail_json(msg="lunacm '%s' failed: %s -- %s" % (cmd, status, text[-300:]))
        src_objects = parse_int(res[2][1], "Number of objects")
        source = {"label": src["label"], "serial": src["serial"], "objects": src_objects}
        backup, age_hours = None, None
        if not res[4][2]:
            problems.append("backup partition %s not found on slot %d (%s)" % (bk_name, p["backup_slot"], res[4][3]))
        else:
            text = res[4][1]
            backup = {"name": bk_name, "source_serial": kv(text, "Source Partition SN"),
                      "objects": parse_int(text, "Number of objects"), "timestamp": kv(text, "Backup Time")}
            ts = parse_ts(backup["timestamp"])
            if ts is None:
                problems.append("could not parse backup time %r" % backup["timestamp"])
            else:
                age_hours = round((datetime.datetime.utcnow() - ts).total_seconds() / 3600, 2)
                if age_hours > p["max_age_hours"]:
                    problems.append("backup is %.1f h old (max %.1f h)" % (age_hours, p["max_age_hours"]))
            if backup["source_serial"] and backup["source_serial"] != src["serial"]:
                problems.append("backup was taken from SN %s, not the source SN %s" % (backup["source_serial"], src["serial"]))
            if src_objects is not None and backup["objects"] is not None and backup["objects"] != src_objects:
                problems.append("object count differs: source %d, backup %d" % (src_objects, backup["objects"]))
    except LunacmError as exc:
        module.fail_json(msg=str(exc))
    verification = {"ok": not problems, "source": source, "backup": backup, "age_hours": age_hours, "problems": problems}
    if problems and p["fail_on_problem"]:
        module.fail_json(msg="backup verification failed: " + "; ".join(problems), verification=verification, changed=False)
    module.exit_json(changed=False, verification=verification)


if __name__ == "__main__":
    main()
