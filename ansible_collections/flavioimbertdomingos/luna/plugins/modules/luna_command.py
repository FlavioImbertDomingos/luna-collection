#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright (c) 2026 Flavio Domingos
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import absolute_import, division, print_function

__metaclass__ = type

DOCUMENTATION = r"""
---
module: luna_command
short_description: Run a raw LunaSH command on a Luna Network HSM (escape hatch)
version_added: "0.1.0"
description:
  - For everything the typed modules do not cover yet (C(sysconf), C(ntls), C(syslog), C(network) ...).
  - Uses the SSH/LunaSH transport only; parses the C(Command Result) trailer so a failing command fails the task.
  - Not idempotent by itself -- tell Ansible with I(changed) (default C(true)) or pair it with C(changed_when).
extends_documentation_fragment:
  - flavioimbertdomingos.luna.luna.connection
options:
  command:
    description: The LunaSH command line, e.g. C(sysconf ntp status).
    type: str
    required: true
  changed:
    description: What to report as C(changed).
    type: bool
    default: true
  ok_codes:
    description: LunaSH result codes considered success.
    type: list
    elements: int
    default: [0]
author:
  - Flavio Domingos (@FlavioImbertDomingos)
"""

EXAMPLES = r"""
- name: Is NTP healthy?
  flavioimbertdomingos.luna.luna_command:
    host: hsm-01.bank.internal
    ssh_key_file: ~/.ssh/luna_admin
    command: sysconf ntp status
    changed: false
  register: ntp
  delegate_to: localhost
"""

RETURN = r"""
stdout:
  description: LunaSH output without the trailer.
  type: str
  returned: always
stdout_lines:
  description: Same, split in lines.
  type: list
  returned: always
result_code:
  description: The LunaSH result code.
  type: int
  returned: always
"""

from ansible.module_utils.basic import AnsibleModule
from ansible_collections.flavioimbertdomingos.luna.plugins.module_utils.luna import (
    CONNECTION_ARG_SPEC,
    LunaError,
    LunashBackend,
)


def main():
    spec = dict(CONNECTION_ARG_SPEC)
    spec.update(
        command=dict(type="str", required=True),
        changed=dict(type="bool", default=True),
        ok_codes=dict(type="list", elements="int", default=[0]),
    )
    module = AnsibleModule(argument_spec=spec, supports_check_mode=False)
    b = LunashBackend(module)
    try:
        out = b.run(module.params["command"], ok_codes=tuple(module.params["ok_codes"]))
    except LunaError as exc:
        module.fail_json(msg=str(exc))
    module.exit_json(changed=module.params["changed"], stdout=out, stdout_lines=out.splitlines(),
                     result_code=b.last_code, transport="lunash")


if __name__ == "__main__":
    main()
