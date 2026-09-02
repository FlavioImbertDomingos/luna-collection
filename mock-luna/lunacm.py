#!/usr/bin/env python3
"""A fake LunaCM (the *client-side* Luna shell: slots, HA groups, backups).

Real LunaCM is interactive. The collection drives it the same way you would in a script —
one command per line on stdin — so this fake reads stdin (or `-f file`) and runs the lines in
order, keeping a current slot and a login state, echoing `lunacm:> …` like the real one:

    printf 'slot list\\nhagroup listGroups\\n' | python3 lunacm.py

State lives in the mock appliance (MOCK_URL) under the "client" key. Not a security product.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
import urllib.request

MOCK_URL = os.environ.get("MOCK_URL", "https://127.0.0.1:8443").rstrip("/")
_CTX = __import__("ssl")._create_unverified_context() if MOCK_URL.startswith("https") else None  # mock only
CO_PASSWORD = os.environ.get("MOCK_CO_PASSWORD", "co-password")


def load():
    with urllib.request.urlopen(f"{MOCK_URL}/mock/state", timeout=10, context=_CTX) as r:  # noqa: S310
        return json.load(r)


def save(state):
    req = urllib.request.Request(
        f"{MOCK_URL}/mock/state",
        data=json.dumps(state).encode(),
        method="PUT",
        headers={"Content-Type": "application/json"},
    )
    urllib.request.urlopen(req, timeout=10, context=_CTX).read()  # noqa: S310


def opts(argv):
    out, i = {}, 0
    while i < len(argv):
        a = argv[i]
        if a.startswith("-"):
            key = a.lstrip("-").lower()
            if i + 1 < len(argv) and not argv[i + 1].startswith("-"):
                out[key] = argv[i + 1]
                i += 2
                continue
            out[key] = True
        i += 1
    return out


class Session:
    def __init__(self):
        self.slot = "0"
        self.logged_in = {}

    def out(self, text, code=0):
        print(text.rstrip("\n"))
        print()
        print(f"Command Result : {'No Error' if code == 0 else f'0x{code:x} (CKR_GENERAL_ERROR)'}")
        return code

    def slot_or_fail(self, st, slot):
        s = st["client"]["slots"].get(str(slot))
        if not s:
            raise ValueError(f"Slot {slot} not found.")
        return s

    # ---- commands
    def slot_list(self, st, o):
        lines = []
        for sid, s in sorted(st["client"]["slots"].items(), key=lambda kv: int(kv[0])):
            model = "Luna Backup HSM (G7)" if s["kind"] == "backup" else "LunaSA 7.8.4"
            lines += [
                f"   Slot Id ->              {sid}",
                f"   Label ->                {s['label']}",
                f"   Serial Number ->        {s['serial']}",
                f"   Model ->                {model}",
                "   Firmware Version ->     7.8.4",
                "   Slot Status ->          Present",
                "",
            ]
        for g, grp in st["client"]["ha_groups"].items():
            lines += [
                f"   Slot Id ->              {grp.get('slot', 5)}",
                f"   HSM Label ->            {g}",
                f"   HSM Serial Number ->    {grp['serial']}",
                "   HSM Model ->            LunaVirtual",
                "   Slot Status ->          Present",
                "",
            ]
        lines.append(f"   Current Slot Id: {self.slot}")
        return self.out("\n".join(lines))

    def slot_set(self, st, o):
        self.slot_or_fail(st, o["slot"])
        self.slot = str(o["slot"])
        return self.out(f"   Current Slot Id: {self.slot}")

    def role_login(self, st, o):
        if o.get("password") != CO_PASSWORD:
            return self.out("   Error: login failed (CKR_PIN_INCORRECT)", 0xA0)
        self.logged_in[self.slot] = o.get("name", "co")
        return self.out(f"   User is logged in as {o.get('name', 'co')} on slot {self.slot}")

    def partition_contents(self, st, o):
        s = self.slot_or_fail(st, self.slot)
        if self.slot not in self.logged_in:
            return self.out("   Error: User is not logged in (CKR_USER_NOT_LOGGED_IN)", 0x101)
        return self.out(
            f"   Partition Name: {s['label']}\n   Partition SN: {s['serial']}\n   Number of objects: {s['objects']}"
        )

    def archive_list(self, st, o):
        slot = str(o.get("slot", self.slot))
        s = self.slot_or_fail(st, slot)
        if s["kind"] != "backup":
            return self.out("   Error: slot is not a Backup HSM", 0x5)
        bks = st["client"]["backups"].get(s["serial"], {})
        lines = [
            f"   Backup HSM: {s['label']} (SN {s['serial']})",
            "   Partition Name            Partition SN     Source SN        Objects   Backup Time",
            "   ========================================================================================",
        ]
        for name, b in bks.items():
            lines.append(
                f"   {name:<25} {b.get('serial', '9' + b['source_serial']):<16} {b['source_serial']:<16} "
                f"{b['objects']:<9} {b['timestamp']}"
            )
        return self.out("\n".join(lines))

    def archive_contents(self, st, o):
        slot = str(o.get("slot", self.slot))
        s = self.slot_or_fail(st, slot)
        b = st["client"]["backups"].get(s["serial"], {}).get(o.get("partition", ""))
        if not b:
            return self.out(f"   Error: backup partition {o.get('partition')} not found", 0x5)
        if o.get("password") != CO_PASSWORD:
            return self.out("   Error: login failed (CKR_PIN_INCORRECT)", 0xA0)
        return self.out(
            f"   Partition Name: {o['partition']}\n   Source Partition SN: {b['source_serial']}\n"
            f"   Backup Time: {b['timestamp']}\n   Number of objects: {b['objects']}"
        )

    def archive_backup(self, st, o):
        """`partition archive backup -slot 3 -partition NAME -password P` (source = current slot)."""
        src = self.slot_or_fail(st, self.slot)
        dst = self.slot_or_fail(st, o["slot"])
        if o.get("password") != CO_PASSWORD:
            return self.out("   Error: login failed (CKR_PIN_INCORRECT)", 0xA0)
        name = o.get("partition", src["label"])
        st["client"]["backups"].setdefault(dst["serial"], {})[name] = {
            "source_serial": src["serial"],
            "objects": src["objects"],
            "timestamp": dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        save(st)
        return self.out(f"   Backup of partition {src['label']} to {name} complete. {src['objects']} objects copied.")

    def hagroup(self, st, sub, o):
        groups = st["client"]["ha_groups"]
        if sub == "listgroups":
            if not groups:
                return self.out("   No HA groups defined.")
            lines = [
                "   HA auto recovery:  enabled",
                "   HA recovery mode:  activeBasic",
                "   HA logging:  disabled",
                "",
            ]
            for i, (label, g) in enumerate(groups.items()):
                lines += [
                    f"   HA Group Label:  {label}",
                    f"   HA Group Number:  {g['serial']}",
                    f"   HA Group Slot ID:  {g.get('slot', 5 + i)}",
                    "   Synchronization:  enabled",
                    f"   Group Members:  {', '.join(g['members'])}",
                    "   Needs sync:  no",
                    "   Standby Members:  <none>",
                    "",
                ]
            return self.out("\n".join(lines))
        if sub == "haonly":
            if o.get("enable") or o.get("disable"):
                st["client"]["haonly"] = bool(o.get("enable"))
                save(st)
            return self.out(f"   HAOnly mode is {'enabled' if st['client'].get('haonly') else 'disabled'}.")
        if sub == "creategroup":
            label = o["label"]
            if label in groups:
                return self.out(f"   Error: HA group {label} already exists", 0x5)
            if o.get("password") != CO_PASSWORD:
                return self.out("   Error: login failed (CKR_PIN_INCORRECT)", 0xA0)
            if not any(s["serial"] == o["serialnumber"] for s in st["client"]["slots"].values()):
                return self.out(f"   Error: no slot with serial {o['serialnumber']}", 0x5)
            groups[label] = {"serial": "1" + o["serialnumber"], "members": [o["serialnumber"]], "haonly": False}
            save(st)
            return self.out(f"   New group with label {label} created with group number {groups[label]['serial']}.")
        g = groups.get(o.get("group", o.get("label")))
        if not g:
            return self.out(f"   Error: HA group {o.get('group')} not found", 0x5)
        if sub == "deletegroup":
            del groups[o.get("label", o.get("group"))]
            save(st)
            return self.out("   HA group deleted.")
        if sub in ("addmember", "removemember"):
            if o.get("password") != CO_PASSWORD:
                return self.out("   Error: login failed (CKR_PIN_INCORRECT)", 0xA0)
            sn = o["serialnumber"]
            if sub == "addmember":
                if sn in g["members"]:
                    return self.out(f"   Error: member {sn} already in group", 0x5)
                if not any(s["serial"] == sn for s in st["client"]["slots"].values()):
                    return self.out(f"   Error: no slot with serial {sn}", 0x5)
                g["members"].append(sn)
            else:
                if sn not in g["members"]:
                    return self.out(f"   Error: member {sn} not in group", 0x5)
                g["members"].remove(sn)
            save(st)
            return self.out(f"   Member {sn} {'added to' if sub == 'addmember' else 'removed from'} group.")
        return self.out(f"   Error: unknown hagroup command {sub}", 0x5)

    def run(self, line):
        words = re.split(r"\s+", line.strip())
        if not words or not words[0]:
            return 0
        print(f"lunacm:> {line.strip()}")
        st = load()
        g, sub, o = words[0].lower(), (words[1].lower() if len(words) > 1 else ""), opts(words[2:])
        try:
            if g == "slot" and sub == "list":
                return self.slot_list(st, o)
            if g == "slot" and sub == "set":
                return self.slot_set(st, o)
            if g == "role" and sub == "login":
                return self.role_login(st, o)
            if g == "role" and sub == "logout":
                self.logged_in.pop(self.slot, None)
                return self.out("   Logged out.")
            if g == "partition" and sub == "contents":
                return self.partition_contents(st, o)
            if g == "partition" and sub == "archive":
                action = words[2].lower() if len(words) > 2 else ""
                o = opts(words[3:])
                return {"list": self.archive_list, "contents": self.archive_contents, "backup": self.archive_backup}[
                    action
                ](st, o)
            if g == "hagroup":
                return self.hagroup(st, sub, o)
            if g == "exit":
                return 0
        except (KeyError, ValueError) as exc:
            return self.out(f"   Error: {exc}", 0x5)
        return self.out(f"   Error: unknown command {line.strip()}", 0x5)


def main(argv):
    if "-f" in argv:
        with open(argv[argv.index("-f") + 1]) as f:
            text = f.read()
    else:
        text = sys.stdin.read()
    sess, rc = Session(), 0
    print("LunaCM v10.7.0 (mock). Copyright (c) Thales Group. All rights reserved.\n")
    for line in text.splitlines():
        rc = sess.run(line) or rc
    return 0  # like the real shell: the per-command "Command Result" lines carry the status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
