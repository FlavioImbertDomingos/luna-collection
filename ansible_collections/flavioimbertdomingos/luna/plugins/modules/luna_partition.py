#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright (c) 2026 Flavio Domingos
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import absolute_import, division, print_function

__metaclass__ = type

DOCUMENTATION = r"""
---
module: luna_partition
short_description: Create, resize or delete a partition on a Luna Network HSM
version_added: "0.1.0"
description:
  - Idempotent partition management on the appliance side (C(partition create/resize/delete)).
  - Initialising the partition (setting the Partition SO / Crypto Officer credentials) happens from a
    client with LunaCM and is deliberately out of scope here -- it needs the PED or a human-held password.
  - Deleting a partition destroys every key in it. The module refuses unless I(force=true).
extends_documentation_fragment:
  - flavioimbertdomingos.luna.luna.connection
options:
  name:
    description: Partition label.
    type: str
    required: true
  state:
    description: Whether the partition should exist.
    type: str
    choices: [present, absent]
    default: present
  size:
    description:
      - Storage size in bytes. On create it is passed through; on an existing partition a different value
        triggers C(partition resize). Omit to keep the appliance default / current size.
    type: int
  force:
    description: Required to delete a partition that holds objects, or to shrink one.
    type: bool
    default: false
author:
  - Flavio Domingos (@FlavioImbertDomingos)
"""

EXAMPLES = r"""
- name: Tokenization partition, 4 MiB
  flavioimbertdomingos.luna.luna_partition:
    host: hsm-01.bank.internal
    password: "{{ luna_admin_password }}"
    name: payments-tokenization
    size: 4194304
  delegate_to: localhost

- name: Decommissioned partition (destroys keys -> force)
  flavioimbertdomingos.luna.luna_partition:
    host: hsm-01.bank.internal
    password: "{{ luna_admin_password }}"
    name: legacy-swift
    state: absent
    force: true
  delegate_to: localhost
"""

RETURN = r"""
partition:
  description: The partition after the change (label, serial, size, used, objects), or null when absent.
  type: dict
  returned: always
transport:
  description: rest or lunash.
  type: str
  returned: always
"""

from ansible.module_utils.basic import AnsibleModule
from ansible_collections.flavioimbertdomingos.luna.plugins.module_utils.luna import (
    CONNECTION_ARG_SPEC,
    LunaError,
    finish,
    get_backend,
)


def main():
    spec = dict(CONNECTION_ARG_SPEC)
    spec.update(
        name=dict(type="str", required=True),
        state=dict(type="str", choices=["present", "absent"], default="present"),
        size=dict(type="int"),
        force=dict(type="bool", default=False),
    )
    module = AnsibleModule(argument_spec=spec, supports_check_mode=True)
    p = module.params
    name, state, size = p["name"], p["state"], p["size"]
    result = dict(changed=False, partition=None)
    try:
        b = get_backend(module)
        parts = b.list_partitions()
        current = parts.get(name)
        before = dict(current, label=name) if current else None

        if state == "absent":
            if current:
                if current.get("objects") and not p["force"]:
                    module.fail_json(msg="partition %s holds %d objects; deleting destroys them -- set force=true"
                                     % (name, current["objects"]))
                result["changed"] = True
                if not module.check_mode:
                    b.delete_partition(name)
            after = None
        else:
            if not current:
                result["changed"] = True
                if not module.check_mode:
                    b.create_partition(name, size)
                    current = b.list_partitions().get(name)
                after = current or {"serial": None, "size": size, "used": 0, "objects": 0}
            else:
                after = dict(current)
                if size and size != current.get("size"):
                    if size < (current.get("used") or 0):
                        module.fail_json(msg="cannot shrink %s below its used storage (%s bytes)" % (name, current["used"]))
                    if size < current["size"] and not p["force"]:
                        module.fail_json(msg="shrinking %s from %s to %s needs force=true" % (name, current["size"], size))
                    result["changed"] = True
                    if not module.check_mode:
                        b.resize_partition(name, size)
                        after = b.list_partitions().get(name, after)
                    else:
                        after["size"] = size
            after = dict(after, label=name)
        result["partition"] = after
        if module._diff:
            result["diff"] = {"before": before or {}, "after": after or {}}
    except LunaError as exc:
        module.fail_json(msg=str(exc))
    finish(module, b, result)


if __name__ == "__main__":
    main()
