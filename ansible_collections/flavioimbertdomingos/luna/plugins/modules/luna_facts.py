#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright (c) 2026 Flavio Domingos
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import absolute_import, division, print_function

__metaclass__ = type

DOCUMENTATION = r"""
---
module: luna_facts
short_description: Gather facts from a Thales Luna Network HSM appliance
version_added: "0.1.0"
description:
  - Returns the HSM identity, storage, partitions (with serials and object counts), HSM policies,
    appliance users/roles and registered NTLS clients as C(ansible_facts.luna).
  - Read-only. Works with the C(monitor) role over REST.
extends_documentation_fragment:
  - flavioimbertdomingos.luna.luna.connection
options:
  gather:
    description: Which sections to collect.
    type: list
    elements: str
    choices: [hsm, partitions, policies, partition_policies, users, clients]
    default: [hsm, partitions, policies, users, clients]
author:
  - Flavio Domingos (@FlavioImbertDomingos)
"""

EXAMPLES = r"""
- name: What is on this HSM?
  flavioimbertdomingos.luna.luna_facts:
    host: hsm-01.bank.internal
    username: monitor
    password: "{{ lookup('env', 'LUNA_PASSWORD') }}"
    ca_path: /etc/ssl/certs/bank-ca.pem
  delegate_to: localhost

- name: Show partitions and who may use them
  ansible.builtin.debug:
    msg: "{{ item.key }} (SN {{ item.value.serial }}) objects={{ item.value.objects }}"
  loop: "{{ ansible_facts.luna.partitions | dict2items }}"
"""

RETURN = r"""
ansible_facts:
  description: Facts under C(luna).
  returned: always
  type: dict
  contains:
    luna:
      description: HSM facts.
      type: dict
      returned: always
      contains:
        hsm:
          description: Serial, label, model, firmware, FIPS mode, storage, partition counts.
          type: dict
          returned: when gathered
        partitions:
          description: Mapping label -> {serial, size, used, objects, state}.
          type: dict
          returned: when gathered
        policies:
          description: HSM policies id -> {name, value, destructive}.
          type: dict
          returned: when gathered
        partition_policies:
          description: Partition label -> policies.
          type: dict
          returned: when gathered
        users:
          description: Appliance users name -> {roles, status}.
          type: dict
          returned: when gathered
        clients:
          description: NTLS clients name -> {hostname, ip, partitions}.
          type: dict
          returned: when gathered
transport:
  description: Which transport answered (rest or lunash).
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
    spec["gather"] = dict(type="list", elements="str", default=["hsm", "partitions", "policies", "users", "clients"],
                          choices=["hsm", "partitions", "policies", "partition_policies", "users", "clients"])
    module = AnsibleModule(argument_spec=spec, supports_check_mode=True)
    try:
        b = get_backend(module)
        want = set(module.params["gather"])
        facts = {}
        if "hsm" in want:
            facts["hsm"] = b.hsm_info()
        if want & {"partitions", "partition_policies"}:
            facts["partitions"] = b.list_partitions()
        if "policies" in want:
            facts["policies"] = b.get_policies("hsm")
        if "partition_policies" in want:
            facts["partition_policies"] = {label: b.get_policies("partition", label) for label in facts["partitions"]}
        if "users" in want:
            facts["users"] = b.list_users()
        if "clients" in want:
            facts["clients"] = b.list_clients()
    except LunaError as exc:
        module.fail_json(msg=str(exc))
    finish(module, b, dict(changed=False, ansible_facts={"luna": facts}))


if __name__ == "__main__":
    main()
