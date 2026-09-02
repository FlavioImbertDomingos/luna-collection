#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright (c) 2026 Flavio Domingos
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import absolute_import, division, print_function

__metaclass__ = type

DOCUMENTATION = r"""
---
module: luna_client
short_description: Register an NTLS client and assign partitions on a Luna Network HSM
version_added: "0.1.0"
description:
  - Idempotent NTLS client registration (C(client register/delete)) and partition assignment
    (C(client assignPartition/revokePartition)). I(partitions) is the exact set the client may use;
    extra assignments are revoked.
  - Registering a client needs the client's certificate on the appliance first (C(scp client.pem admin@hsm:)
    -- the classic step 1 of NTLS setup). That transfer is a plain file copy and stays outside this module.
extends_documentation_fragment:
  - flavioimbertdomingos.luna.luna.connection
options:
  name:
    description: Client name (must match the certificate's CN / file name on the appliance).
    type: str
    required: true
  state:
    description: Whether the client should be registered.
    type: str
    choices: [present, absent]
    default: present
  hostname:
    description: Client hostname (mutually exclusive with I(ip)); required on first registration.
    type: str
  ip:
    description: Client IP (mutually exclusive with I(hostname)).
    type: str
  partitions:
    description: Exact set of partition labels assigned to the client.
    type: list
    elements: str
    default: []
author:
  - Flavio Domingos (@FlavioImbertDomingos)
"""

EXAMPLES = r"""
- name: Payments app servers may use the tokenization partition
  flavioimbertdomingos.luna.luna_client:
    host: hsm-01.bank.internal
    password: "{{ luna_admin_password }}"
    name: "{{ item }}"
    hostname: "{{ item }}.bank.internal"
    partitions: [payments-tokenization]
  loop: [app-1, app-2, app-3]
  delegate_to: localhost

- name: Old CA server loses access
  flavioimbertdomingos.luna.luna_client:
    host: hsm-01.bank.internal
    password: "{{ luna_admin_password }}"
    name: ca-legacy
    state: absent
  delegate_to: localhost
"""

RETURN = r"""
client:
  description: The client after the change (name, hostname, ip, partitions) or null.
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
        hostname=dict(type="str"),
        ip=dict(type="str"),
        partitions=dict(type="list", elements="str", default=[]),
    )
    module = AnsibleModule(argument_spec=spec, supports_check_mode=True, mutually_exclusive=[("hostname", "ip")])
    p = module.params
    name, want = p["name"], sorted(set(p["partitions"]))
    result = dict(changed=False, client=None)
    try:
        b = get_backend(module)
        clients = b.list_clients()
        current = clients.get(name)
        before = dict(current, name=name) if current else None
        if p["state"] == "absent":
            if current:
                result["changed"] = True
                if not module.check_mode:
                    b.delete_client(name)
            after = None
        else:
            if not current:
                if not (p["hostname"] or p["ip"]):
                    module.fail_json(msg="hostname or ip is required to register client %s" % name)
                result["changed"] = True
                if not module.check_mode:
                    b.register_client(name, p["hostname"], p["ip"])
                have = []
            else:
                have = sorted(current["partitions"])
            to_add, to_del = sorted(set(want) - set(have)), sorted(set(have) - set(want))
            if to_add or to_del:
                result["changed"] = True
                existing = b.list_partitions()
                missing = [x for x in to_add if x not in existing]
                if missing and not module.check_mode:
                    module.fail_json(msg="cannot assign unknown partition(s) %s to %s" % (", ".join(missing), name))
                if missing:
                    result["msg"] = "partition(s) %s do not exist yet; would be assigned once created" % ", ".join(missing)
                if not module.check_mode:
                    for part in to_add:
                        b.assign_partition(name, part)
                    for part in to_del:
                        b.revoke_partition(name, part)
            after = {"name": name, "hostname": p["hostname"] if not current else current.get("hostname"),
                     "ip": p["ip"] if not current else current.get("ip"), "partitions": want}
        result["client"] = after
        if module._diff:
            result["diff"] = {"before": before or {}, "after": after or {}}
    except LunaError as exc:
        module.fail_json(msg=str(exc))
    finish(module, b, result)


if __name__ == "__main__":
    main()
