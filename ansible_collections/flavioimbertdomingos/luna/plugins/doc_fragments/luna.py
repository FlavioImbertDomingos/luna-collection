# -*- coding: utf-8 -*-
# Copyright (c) 2026 Flavio Domingos
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import absolute_import, division, print_function

__metaclass__ = type


class ModuleDocFragment(object):
    CONNECTION = r"""
options:
  host:
    description: Appliance hostname or IP.
    type: str
    required: true
  port:
    description: REST API port.
    type: int
    default: 8443
  username:
    description: Appliance user for the REST API (needs the C(admin) role for changes; C(monitor) is enough for facts).
    type: str
    default: admin
  password:
    description: REST API password. Pass it from a vault or C(lookup('env', 'LUNA_PASSWORD')); never literal.
    type: str
  validate_certs:
    description: Verify the appliance TLS certificate. Turn off only in a lab.
    type: bool
    default: true
  ca_path:
    description: CA bundle that signed the appliance certificate.
    type: path
  transport:
    description:
      - C(rest) uses the REST API only. C(lunash) uses the LunaSH admin shell over SSH only.
      - C(auto) tries REST first and falls back to LunaSH if the REST service is unreachable, disabled or
        answers 5xx; the result then carries C(transport=lunash) and a warning.
    type: str
    choices: [auto, rest, lunash]
    default: auto
  lunash_command:
    description:
      - Override how LunaSH is reached. The LunaSH command line is appended as one argument.
      - Default is C(ssh [-i ssh_key_file] -p ssh_port ssh_user@host). Handy for jump hosts
        (C(ssh bastion ssh admin@hsm)) or the mock (C(python3 mock-luna/lunash.py)).
    type: str
  ssh_user:
    description: LunaSH user for the SSH fallback.
    type: str
    default: admin
  ssh_port:
    description: SSH port of the appliance.
    type: int
    default: 22
  ssh_key_file:
    description: Private key for the SSH fallback (recommended over passwords).
    type: path
  ssh_password:
    description: Password for the SSH fallback; requires C(sshpass) on the host running the module.
    type: str
  ssh_strict_host_key:
    description: C(StrictHostKeyChecking=yes) (default) or C(accept-new).
    type: bool
    default: true
  timeout:
    description: Per-request / per-command timeout in seconds.
    type: int
    default: 30
notes:
  - "Runs on the Ansible controller (or a jump host) with C(delegate_to) / C(connection=local); nothing is installed on the appliance."
  - The REST API paths follow the Thales Luna Network HSM REST API reference; the LunaSH commands follow the
    LunaSH 7.x reference. Both were validated against the bundled mock, not a real appliance -- see README.
"""

    LUNACM = r"""
options:
  lunacm_command:
    description:
      - How to start LunaCM on this host. Commands are fed on stdin, one per line, like a script.
      - Point it at the mock for demos (C(python3 mock-luna/lunacm.py)).
    type: str
    default: /usr/safenet/lunaclient/bin/lunacm
  timeout:
    description: Seconds to wait for LunaCM.
    type: int
    default: 120
notes:
  - Runs on a Luna *client* host (where the Luna client software and LunaCM are installed), because HA groups and
    Backup HSM slots exist on the client, not on the appliance.
"""
