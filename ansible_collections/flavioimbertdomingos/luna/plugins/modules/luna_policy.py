#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright (c) 2026 Flavio Domingos
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import absolute_import, division, print_function

__metaclass__ = type

DOCUMENTATION = r"""
---
module: luna_policy
short_description: Set an HSM or partition policy on a Luna Network HSM
version_added: "0.1.0"
description:
  - Idempotently sets one policy (C(hsm changePolicy) / C(partition changePolicy)); nothing happens when the
    value already matches.
  - Some HSM policies are B(destructive) -- changing them zeroizes the HSM (all partitions, all keys). The
    module refuses those unless I(allow_destructive=true), and never passes C(-force) otherwise.
  - "Policy ids and names differ slightly per firmware; run M(flavioimbertdomingos.luna.luna_facts) with
    C(gather=[policies]) to see what your HSM offers."
extends_documentation_fragment:
  - flavioimbertdomingos.luna.luna.connection
options:
  scope:
    description: HSM-wide policy or a partition policy.
    type: str
    choices: [hsm, partition]
    default: partition
  partition:
    description: Partition label (required when I(scope=partition)).
    type: str
  policy:
    description: Policy id (the C(Code) column of C(showPolicies)), e.g. C(22) for "Allow activation".
    type: int
    required: true
  value:
    description: Desired value. C(on)/C(off)/C(true)/C(false) are accepted for boolean policies.
    type: raw
    required: true
  allow_destructive:
    description: Permit a destructive HSM policy change (zeroizes the HSM).
    type: bool
    default: false
author:
  - Flavio Domingos (@FlavioImbertDomingos)
"""

EXAMPLES = r"""
- name: Allow activation on the tokenization partition
  flavioimbertdomingos.luna.luna_policy:
    host: hsm-01.bank.internal
    password: "{{ luna_admin_password }}"
    partition: payments-tokenization
    policy: 22
    value: on
  delegate_to: localhost

- name: Lock down max failed logins (numeric policy)
  flavioimbertdomingos.luna.luna_policy:
    host: hsm-01.bank.internal
    password: "{{ luna_admin_password }}"
    partition: payments-tokenization
    policy: 20
    value: 5
  delegate_to: localhost

- name: Force FIPS mode -- destructive, so be explicit
  flavioimbertdomingos.luna.luna_policy:
    host: hsm-01.bank.internal
    password: "{{ luna_admin_password }}"
    scope: hsm
    policy: 12
    value: off
    allow_destructive: true
  delegate_to: localhost
"""

RETURN = r"""
policy:
  description: The policy after the change (id, name, value, destructive).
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


def to_int(value):
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    s = str(value).strip().lower()
    if s in ("on", "true", "yes", "enabled"):
        return 1
    if s in ("off", "false", "no", "disabled"):
        return 0
    if s.isdigit():
        return int(s)
    raise ValueError("cannot interpret policy value %r" % value)


def main():
    spec = dict(CONNECTION_ARG_SPEC)
    spec.update(
        scope=dict(type="str", choices=["hsm", "partition"], default="partition"),
        partition=dict(type="str"),
        policy=dict(type="int", required=True),
        value=dict(type="raw", required=True),
        allow_destructive=dict(type="bool", default=False),
    )
    module = AnsibleModule(argument_spec=spec, supports_check_mode=True,
                           required_if=[("scope", "partition", ["partition"])])
    p = module.params
    pid = str(p["policy"])
    try:
        want = to_int(p["value"])
    except ValueError as exc:
        module.fail_json(msg=str(exc))
    result = dict(changed=False)
    try:
        b = get_backend(module)
        if p["scope"] == "partition" and p["partition"] not in b.list_partitions():
            if module.check_mode:
                # typical in a --check run of the baseline role: the partition itself is still to be created
                finish(module, b, dict(changed=True, policy={"id": int(pid), "value": want},
                                       msg="partition %s does not exist yet; policy would be set after it is created"
                                       % p["partition"]))
            module.fail_json(msg="partition %s does not exist" % p["partition"])
        table = b.get_policies(p["scope"], p["partition"])
        pol = table.get(pid)
        if pol is None:
            module.fail_json(msg="policy %s not found in %s policies; known ids: %s"
                             % (pid, p["scope"], ", ".join(sorted(table, key=int))))
        before = dict(pol, id=int(pid))
        after = dict(before)
        if pol["value"] != want:
            if pol["destructive"] and p["scope"] == "hsm" and not p["allow_destructive"]:
                module.fail_json(msg="HSM policy %s (%s) is destructive: changing it zeroizes the HSM. "
                                     "Set allow_destructive=true if you really mean it." % (pid, pol["name"]))
            result["changed"] = True
            if not module.check_mode:
                b.set_policy(p["scope"], p["partition"], pid, want, force=p["allow_destructive"])
                after = dict(b.get_policies(p["scope"], p["partition"]).get(pid, pol), id=int(pid))
            else:
                after["value"] = want
        result["policy"] = after
        if module._diff:
            result["diff"] = {"before": {"value": before["value"]}, "after": {"value": after["value"]}}
    except LunaError as exc:
        module.fail_json(msg=str(exc))
    finish(module, b, result)


if __name__ == "__main__":
    main()
