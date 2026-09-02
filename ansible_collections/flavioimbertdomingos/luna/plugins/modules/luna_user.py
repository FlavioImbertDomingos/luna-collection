#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright (c) 2026 Flavio Domingos
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import absolute_import, division, print_function

__metaclass__ = type

DOCUMENTATION = r"""
---
module: luna_user
short_description: Manage appliance users and their roles on a Luna Network HSM
version_added: "0.1.0"
description:
  - Idempotent appliance user accounts (C(user add/delete)) and their LunaSH roles
    (C(user role add/delete)) -- C(admin), C(operator), C(monitor), C(audit) and custom roles.
  - Passwords are not managed here. LunaSH sets the initial password interactively on C(user add)
    and forces a change at first login; that step stays human.
  - These are the *appliance* users. The HSM roles (HSM SO, Partition SO, Crypto Officer, Crypto User)
    are set from a client with LunaCM and are out of scope.
extends_documentation_fragment:
  - flavioimbertdomingos.luna.luna.connection
options:
  name:
    description: Appliance user name.
    type: str
    required: true
  state:
    description: Whether the user should exist.
    type: str
    choices: [present, absent]
    default: present
  roles:
    description: The exact set of roles the user must have. Roles not listed are removed.
    type: list
    elements: str
    default: []
author:
  - Flavio Domingos (@FlavioImbertDomingos)
"""

EXAMPLES = r"""
- name: Prometheus scrapes with a monitor-only account
  flavioimbertdomingos.luna.luna_user:
    host: hsm-01.bank.internal
    password: "{{ luna_admin_password }}"
    name: prom-exporter
    roles: [monitor]
  delegate_to: localhost

- name: Contractor account gone
  flavioimbertdomingos.luna.luna_user:
    host: hsm-01.bank.internal
    password: "{{ luna_admin_password }}"
    name: contractor
    state: absent
  delegate_to: localhost
"""

RETURN = r"""
user:
  description: The user after the change (name, roles, status) or null.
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
        roles=dict(type="list", elements="str", default=[]),
    )
    module = AnsibleModule(argument_spec=spec, supports_check_mode=True)
    p = module.params
    name, roles = p["name"], sorted(set(p["roles"]))
    result = dict(changed=False, user=None)
    try:
        b = get_backend(module)
        users = b.list_users()
        current = users.get(name)
        before = dict(current, name=name) if current else None
        if p["state"] == "absent":
            if current:
                if name == "admin":
                    module.fail_json(msg="refusing to delete the built-in admin user")
                result["changed"] = True
                if not module.check_mode:
                    b.delete_user(name)
            after = None
        else:
            if not current:
                result["changed"] = True
                if not module.check_mode:
                    b.add_user(name, roles)
                after = {"name": name, "roles": roles, "status": "enabled"}
            elif sorted(current["roles"]) != roles:
                result["changed"] = True
                if not module.check_mode:
                    b.set_user_roles(name, roles, current["roles"])
                after = dict(current, name=name, roles=roles)
            else:
                after = dict(current, name=name)
        result["user"] = after
        if module._diff:
            result["diff"] = {"before": before or {}, "after": after or {}}
    except LunaError as exc:
        module.fail_json(msg=str(exc))
    finish(module, b, result)


if __name__ == "__main__":
    main()
