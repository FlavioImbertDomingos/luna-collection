# -*- coding: utf-8 -*-
# Copyright (c) 2026 Flavio Domingos
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Client-side driver: run LunaCM commands on a Luna client host and parse the answers.

LunaCM is interactive; we feed it one command per line on stdin (exactly what you would
type) and cut the transcript on the ``Command Result : …`` trailer that ends every command.
HA groups and backups live on the *client*, which is why these modules run there and not on
the appliance.
"""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import re
import shlex

LUNACM_ARG_SPEC = dict(
    lunacm_command=dict(type="str", default="/usr/safenet/lunaclient/bin/lunacm"),
    timeout=dict(type="int", default=120),
)

_TRAILER = re.compile(r"Command Result\s*:\s*(.+)")


class LunacmError(Exception):
    pass


class Lunacm(object):
    def __init__(self, module):
        self.m = module
        self.argv = shlex.split(module.params["lunacm_command"])

    def run(self, commands, secrets=()):
        """Run ``commands`` (list of str) in one LunaCM session.

        Returns a list of (command, output, ok, status) tuples. ``secrets`` are scrubbed
        from anything that could end up in a result/log.
        """
        script = "\n".join(commands) + "\nexit\n"
        rc, out, err = self.m.run_command(self.argv, data=script, binary_data=False, use_unsafe_shell=False)
        transcript = (out or "") + ("\n" + err if err else "")
        for s in secrets:
            if s:
                transcript = transcript.replace(s, "********")
        if rc != 0 and "Command Result" not in transcript:
            raise LunacmError("lunacm could not be run (rc=%s): %s" % (rc, transcript.strip()[:400]))
        chunks, results = _TRAILER.split(transcript), []
        # split() yields: text0, status0, text1, status1, ... ; pair them with the commands in order
        for i, cmd in enumerate(commands):
            if 2 * i + 1 >= len(chunks):
                results.append((cmd, "", False, "no result"))
                continue
            text, status = chunks[2 * i].strip(), chunks[2 * i + 1].strip()
            ok = status.lower().startswith("no error") or status.startswith("0 ")
            results.append((_scrub(cmd, secrets), text, ok, status))
        return results

    def run_ok(self, commands, secrets=()):
        """Like run() but fail on the first command that is not OK."""
        results = self.run(commands, secrets)
        for cmd, text, ok, status in results:
            if not ok:
                raise LunacmError("lunacm '%s' failed: %s -- %s" % (cmd, status, text[-300:]))
        return results


def _scrub(text, secrets):
    for s in secrets:
        if s:
            text = text.replace(s, "********")
    return text


def kv(text, key):
    m = re.search(r"^\s*%s\s*:\s*(.+?)\s*$" % re.escape(key), text, re.M)
    return m.group(1) if m else None


def parse_slots(text):
    """`slot list` -> {slot_id: {label, serial, model}} (works for both the "Label ->" and "HSM Label ->" layouts)."""
    slots, current = {}, None
    for line in text.splitlines():
        m = re.match(r"^\s*Slot Id\s*->\s*(\d+)", line)
        if m:
            current = {"label": None, "serial": None, "model": None}
            slots[m.group(1)] = current
            continue
        if current is None:
            continue
        m = re.match(r"^\s*(?:HSM )?(Label|Serial Number|Model)\s*->\s*(.+?)\s*$", line)
        if m:
            current[{"Label": "label", "Serial Number": "serial", "Model": "model"}[m.group(1)]] = m.group(2)
    return slots


def parse_ha_groups(text):
    """`hagroup listGroups` -> {label: {serial, members[], slot}}."""
    groups, current = {}, None
    for line in text.splitlines():
        m = re.match(r"^\s*HA Group Label\s*:\s*(.+?)\s*$", line)
        if m:
            current = {"serial": None, "members": [], "slot": None}
            groups[m.group(1)] = current
            continue
        if current is None:
            continue
        m = re.match(r"^\s*HA Group Number\s*:\s*(\S+)", line)
        if m:
            current["serial"] = m.group(1)
        m = re.match(r"^\s*HA Group Slot ID\s*:\s*(\S+)", line)
        if m:
            current["slot"] = m.group(1)
        m = re.match(r"^\s*Group Members\s*:\s*(.*?)\s*$", line)
        if m:
            current["members"] = [x.strip() for x in m.group(1).split(",") if x.strip() and x.strip() != "<none>"]
    return groups


def parse_archive_list(text):
    """`partition archive list` -> {backup partition name: {serial, source_serial, objects, timestamp}}."""
    out = {}
    for line in text.splitlines():
        m = re.match(r"^\s*(\S+)\s+(\d{5,})\s+(\d{5,})\s+(\d+)\s+(\S+)\s*$", line)
        if m:
            out[m.group(1)] = {"serial": m.group(2), "source_serial": m.group(3), "objects": int(m.group(4)),
                               "timestamp": m.group(5)}
    return out


def parse_int(text, key):
    v = kv(text, key)
    return int(v) if v and v.isdigit() else None
