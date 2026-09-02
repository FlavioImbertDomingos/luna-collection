#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright (c) 2026 Flavio Domingos
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import absolute_import, division, print_function

__metaclass__ = type

DOCUMENTATION = r"""
---
module: luna_ha_group
short_description: Manage a Luna HA group on a client host (LunaCM)
version_added: "0.1.0"
description:
  - Idempotent HA (high-availability) group membership on a Luna client, via LunaCM
    C(hagroup createGroup / addMember / removeMember / deleteGroup).
  - I(members) is the exact list of partition serial numbers; the first one is used to create the group when it
    does not exist yet. Members that are no longer listed are removed.
  - The partitions must already be visible as slots on this client (NTLS registered, same cloning domain).
extends_documentation_fragment:
  - flavioimbertdomingos.luna.luna.lunacm
options:
  label:
    description: HA group label.
    type: str
    required: true
  state:
    description: Whether the group should exist.
    type: str
    choices: [present, absent]
    default: present
  members:
    description: Partition serial numbers that make up the group (exact set, order irrelevant).
    type: list
    elements: str
    default: []
  password:
    description: Crypto Officer password of the member partitions (all members share it in an HA group).
    type: str
  ha_only:
    description: Set LunaCM's HAOnly mode (hide the physical slots, expose only the virtual HA slot). Omit to leave as is.
    type: bool
author:
  - Flavio Domingos (@FlavioImbertDomingos)
"""

EXAMPLES = r"""
- name: Tokenization HA group across two appliances
  flavioimbertdomingos.luna.luna_ha_group:
    label: payments-ha
    members: ["154438865321", "154438865324"]
    password: "{{ lookup('env', 'LUNA_CO_PASSWORD') }}"
    ha_only: true
  # runs on the client host (where lunacm lives) -- no delegate_to
"""

RETURN = r"""
group:
  description: The group after the change (label, serial, members, slot) or null.
  type: dict
  returned: always
"""

from ansible.module_utils.basic import AnsibleModule
from ansible_collections.flavioimbertdomingos.luna.plugins.module_utils.lunacm import (
    LUNACM_ARG_SPEC,
    Lunacm,
    LunacmError,
    parse_ha_groups,
)


def main():
    spec = dict(LUNACM_ARG_SPEC)
    spec.update(
        label=dict(type="str", required=True),
        state=dict(type="str", choices=["present", "absent"], default="present"),
        members=dict(type="list", elements="str", default=[]),
        password=dict(type="str", no_log=True),
        ha_only=dict(type="bool"),
    )
    module = AnsibleModule(argument_spec=spec, supports_check_mode=True,
                           required_if=[("state", "present", ["password"])])
    p = module.params
    label, want, pw = p["label"], [str(m) for m in p["members"]], p["password"]
    result = dict(changed=False, group=None)
    cm = Lunacm(module)
    try:
        groups = parse_ha_groups(cm.run_ok(["hagroup listGroups"])[0][1])
        current = groups.get(label)
        before = dict(current, label=label) if current else None
        cmds = []
        if p["state"] == "absent":
            if current:
                cmds.append("hagroup deleteGroup -label %s" % label)
            after = None
        else:
            if not want:
                module.fail_json(msg="members must list at least one partition serial number")
            have = list(current["members"]) if current else []
            if not current:
                cmds.append("hagroup createGroup -label %s -serialNumber %s -password %s" % (label, want[0], pw))
                have = [want[0]]
            for sn in [m for m in want if m not in have]:
                cmds.append("hagroup addMember -group %s -serialNumber %s -password %s" % (label, sn, pw))
            for sn in [m for m in have if m not in want]:
                cmds.append("hagroup removeMember -group %s -serialNumber %s -password %s" % (label, sn, pw))
            after = {"label": label, "serial": current["serial"] if current else None, "members": sorted(want),
                     "slot": current["slot"] if current else None}
        if p["ha_only"] is not None:
            cur = cm.run_ok(["hagroup haonly -show"])[0][1].lower()
            enabled = "enabled" in cur and "disabled" not in cur
            if enabled != p["ha_only"]:
                cmds.append("hagroup haonly -%s" % ("enable" if p["ha_only"] else "disable"))
        if cmds:
            result["changed"] = True
            if not module.check_mode:
                cm.run_ok(cmds, secrets=[pw])
                if after:
                    fresh = parse_ha_groups(cm.run_ok(["hagroup listGroups"])[0][1]).get(label)
                    if fresh:
                        after = dict(fresh, label=label, members=sorted(fresh["members"]))
        result["group"] = after
        if module._diff:
            result["diff"] = {"before": before or {}, "after": after or {}}
    except LunacmError as exc:
        module.fail_json(msg=str(exc))
    module.exit_json(**result)


if __name__ == "__main__":
    main()
