#!/usr/bin/env python3
"""A fake LunaSH (the appliance admin shell you normally reach with `ssh admin@hsm`).

Usage mirrors how the collection invokes the real thing — the whole LunaSH command comes
as arguments (or on stdin):

    python3 lunash.py partition list
    python3 lunash.py partition create -partition db-tde -size 1048576
    echo "hsm showPolicies" | python3 lunash.py

Output formats copy the LunaSH 7.x reference layouts closely enough for the collection's
parser (which is deliberately tolerant). Every command ends with the LunaSH trailer
`Command Result : N (…)`. State is read from / written to the mock appliance over HTTP
(MOCK_URL, default http://127.0.0.1:8443) so REST and LunaSH always agree.

Not a security product. Demo/test only.
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.request

MOCK_URL = os.environ.get("MOCK_URL", "https://127.0.0.1:8443").rstrip("/")
_CTX = __import__("ssl")._create_unverified_context() if MOCK_URL.startswith("https") else None  # mock only
NUMERIC_PARTITION_POLICIES = {"20", "25", "26"}


# ------------------------------------------------------------------ state I/O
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


# ------------------------------------------------------------------ output helpers
class Fail(Exception):
    def __init__(self, msg, code=65535):
        super().__init__(msg)
        self.code = code


def done(text="", code=0, label="Success"):
    if text:
        print(text.rstrip("\n"))
        print()
    print(f"Command Result : {code} ({label})")
    return code


def opts(argv):
    """`-partition name -size 5` -> {'partition': 'name', 'size': '5', 'force': True}."""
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


def need(o, *keys):
    for k in keys:
        if k not in o:
            raise Fail(f"Missing required parameter: -{k}", 1)


def onoff(pid, pol, numeric):
    return str(pol["value"]) if pid in numeric else ("On" if pol["value"] else "Off")


def policy_table(title, table, numeric):
    lines = [
        f"   {title}",
        "   Description                                        Value      Code      Destructive",
        "   ===========                                        =====      ====      ===========",
    ]
    for pid, pol in sorted(table.items(), key=lambda kv: int(kv[0])):
        lines.append(
            f"   {pol['name']:<50} {onoff(pid, pol, numeric):<10} {pid:<9} {'Yes' if pol['destructive'] else 'No'}"
        )
    return "\n".join(lines)


# ------------------------------------------------------------------ commands
def cmd_hsm(st, sub, o):
    h = st["hsm"]
    if sub == "show":
        used = sum(p["used"] for p in st["partitions"].values())
        return done(
            f"""   Appliance Details:
   ==================
   Software Version:                7.8.4-xxx

   HSM Details:
   ============
   HSM Label:                          {h["label"]}
   Serial #:                           {h["serial"]}
   Firmware:                           {h["firmware"]}
   HSM Model:                          {h["model"]}
   HSM Part Number:                    808-000067-002
   Authentication Method:              Password
   HSM Admin login status:             Not Logged In
   HSM Admin login attempts left:      3 before HSM zeroization!
   RPV Initialized:                    No
   Audit Role Initialized:             Yes
   Remote Login Initialized:           No
   Manually Zeroized:                  No
   Secure Transport Mode:              No
   HSM Tamper State:                   No tamper(s)

   Partitions created on HSM:
   ==========================
   Partition:  {list(st["partitions"].values())[0]["serial"] if st["partitions"] else ""}

   Number of partitions allowed:       {h["partitions_allowed"]}
   Number of partitions created:       {len(st["partitions"])}

   FIPS 140-3 Operation:
   =====================
   The HSM is {"" if h["policies"]["12"]["value"] == 0 else "NOT "}in FIPS 140-3 approved operation mode.

   HSM Storage Information:
   ========================
   Maximum HSM Storage Space (Bytes):  {h["storage_total"]}
   Space In Use (Bytes):               {used}
   Free Space Left (Bytes):            {h["storage_total"] - used}"""
        )
    if sub == "showpolicies":
        return done(policy_table("HSM Policies", h["policies"], set()))
    if sub == "changepolicy":
        need(o, "policy", "value")
        pol = h["policies"].get(str(o["policy"]))
        if not pol:
            raise Fail(f"Invalid policy code: {o['policy']}")
        if pol["destructive"] and not o.get("force"):
            # the real shell prompts "Type 'proceed' to continue"; non-interactive callers must pass -force
            raise Fail("This is a destructive policy change. Re-run with -force to proceed (the HSM will be zeroized).")
        pol["value"] = int(o["value"])
        save(st)
        return done(f"'hsm changePolicy' successful. Policy {o['policy']} is now set to value: {o['value']}")
    raise Fail(f"Unknown hsm command: {sub}")


def cmd_partition(st, sub, o):
    parts = st["partitions"]
    if sub == "list":
        rows = [
            "                                                              Storage (bytes)",
            "                                                    ----------------------------",
            "   Partition          Name                    Objects   Total      Used      Free",
            "   =============================================================================",
        ]
        for label, p in parts.items():
            rows.append(
                f"   {p['serial']:<18} {label:<23} {p['objects']:<9} {p['size']:<10} {p['used']:<9} {p['size'] - p['used']}"
            )
        return done("\n".join(rows))
    need(o, "partition")
    ref = o["partition"]
    label = next((lb for lb, p in parts.items() if ref in (lb, p["serial"])), None)
    if sub == "create":
        if label:
            raise Fail(f"Partition {ref} already exists.")
        if len(parts) >= st["hsm"]["partitions_allowed"]:
            raise Fail("Maximum number of partitions already created.")
        st["next_serial"] += 1
        import copy

        parts[ref] = {
            "serial": str(st["next_serial"]),
            "size": int(o.get("size", 1048576)),
            "used": 0,
            "objects": 0,
            "initialized": False,
            "policies": copy.deepcopy(st["partition_policy_defaults"]),
        }
        save(st)
        return done(
            f"'partition create' successful.\n   Partition {ref} created with serial number {parts[ref]['serial']}."
        )
    if not label:
        raise Fail(f"Partition {ref} does not exist.")
    p = parts[label]
    if sub == "show":
        return done(
            f"""   Partition Name:                  {label}
   Partition SN:                    {p["serial"]}
   Partition Label:                 {label}
   Partition Storage Size (Bytes):  {p["size"]}
   Partition Storage Used (Bytes):  {p["used"]}
   Partition Storage Free (Bytes):  {p["size"] - p["used"]}
   Partition Object Count:          {p["objects"]}
   Partition Initialized:           {"Yes" if p["initialized"] else "No"}"""
        )
    if sub == "delete":
        if not o.get("force"):
            raise Fail("Type 'proceed' to delete the partition, or re-run with -force.")
        del parts[label]
        for c in st["clients"].values():
            c["partitions"] = [x for x in c["partitions"] if x != label]
        save(st)
        return done(f"'partition delete' successful.\n   Partition {label} deleted.")
    if sub == "resize":
        need(o, "size")
        if int(o["size"]) < p["used"]:
            raise Fail("Partition storage in use exceeds requested size.")
        p["size"] = int(o["size"])
        save(st)
        return done("'partition resize' successful.")
    if sub == "showpolicies":
        return done(policy_table(f"Partition Policies for {label}", p["policies"], NUMERIC_PARTITION_POLICIES))
    if sub == "changepolicy":
        need(o, "policy", "value")
        pol = p["policies"].get(str(o["policy"]))
        if not pol:
            raise Fail(f"Invalid policy code: {o['policy']}")
        pol["value"] = int(o["value"])
        save(st)
        return done(f"'partition changePolicy' successful. Policy {o['policy']} is now set to value: {o['value']}")
    raise Fail(f"Unknown partition command: {sub}")


def cmd_client(st, sub, o):
    clients = st["clients"]
    if sub == "list":
        return done(
            "\n".join(f"   registered client {i}: {n}" for i, n in enumerate(clients, 1)) or "   No clients registered."
        )
    need(o, "client")
    name = o["client"]
    if sub == "register":
        if name in clients:
            raise Fail(f"Client {name} already registered.")
        if not (o.get("hostname") or o.get("ip")):
            raise Fail("Either -hostname or -ip is required.", 1)
        clients[name] = {"hostname": o.get("hostname"), "ip": o.get("ip"), "partitions": [], "fingerprint": None}
        save(st)
        return done("'client register' successful.")
    c = clients.get(name)
    if not c:
        raise Fail(f"Client {name} is not registered.")
    if sub == "show":
        parts = " ".join(f'"{p}"' for p in sorted(c["partitions"]))
        who = f"Hostname:    {c['hostname']}" if c.get("hostname") else f"IP:          {c['ip']}"
        return done(f"   ClientID:    {name}\n   {who}\n   Partitions:  {parts}")
    if sub == "delete":
        if not o.get("force"):
            raise Fail("Type 'proceed' to delete the client, or re-run with -force.")
        del clients[name]
        save(st)
        return done("'client delete' successful.")
    if sub in ("assignpartition", "revokepartition"):
        need(o, "partition")
        part = o["partition"]
        if part not in st["partitions"]:
            raise Fail(f"Partition {part} does not exist.")
        if sub == "assignpartition":
            if part in c["partitions"]:
                raise Fail(f"Partition {part} is already assigned to client {name}.")
            c["partitions"].append(part)
        else:
            if part not in c["partitions"]:
                raise Fail(f"Partition {part} is not assigned to client {name}.")
            c["partitions"].remove(part)
        save(st)
        return done(f"'client {sub}' successful.")
    raise Fail(f"Unknown client command: {sub}")


def cmd_user(st, sub, o, rest):
    users = st["users"]
    if sub == "list":
        rows = [
            "   Users         Roles         Status         Radius",
            "   ------------  ------------  -------------  -------",
        ]
        for n, u in users.items():
            rows.append(f"   {n:<13} {','.join(u['roles']) or '-':<13} {u.get('status', 'enabled'):<14} no")
        return done("\n".join(rows))
    if sub == "role":
        action = (rest[0] if rest else "").lower()
        need(o, "username")
        u = users.get(o["username"])
        if not u:
            raise Fail(f"User {o['username']} does not exist.")
        if action == "list":
            return done("\n".join(f"   {r}" for r in u["roles"]) or "   (no roles)")
        need(o, "role")
        if action == "add":
            if o["role"] in u["roles"]:
                raise Fail(f"User already has role {o['role']}.")
            u["roles"] = sorted(set(u["roles"]) | {o["role"]})
        elif action == "delete":
            if o["role"] not in u["roles"]:
                raise Fail(f"User does not have role {o['role']}.")
            u["roles"] = [r for r in u["roles"] if r != o["role"]]
        else:
            raise Fail(f"Unknown user role command: {action}")
        save(st)
        return done(f"'user role {action}' successful.")
    need(o, "username")
    name = o["username"]
    if sub == "add":
        if name in users:
            raise Fail(f"User {name} already exists.")
        users[name] = {"roles": [], "status": "enabled"}
        save(st)
        return done("'user add' successful.")
    if sub == "delete":
        if name not in users:
            raise Fail(f"User {name} does not exist.")
        if name == "admin":
            raise Fail("Cannot delete the admin user.")
        if not o.get("force"):
            raise Fail("Type 'proceed' to delete the user, or re-run with -force.")
        del users[name]
        save(st)
        return done("'user delete' successful.")
    if sub == "show":
        u = users.get(name)
        if not u:
            raise Fail(f"User {name} does not exist.")
        return done(f"   User:    {name}\n   Roles:   {','.join(u['roles'])}\n   Status:  {u.get('status', 'enabled')}")
    raise Fail(f"Unknown user command: {sub}")


def cmd_ntls(st, sub, o):
    if sub == "show":
        return done(f"   NTLS is {'running' if st['ntls']['status'] == 'up' else 'not running'}.")
    raise Fail(f"Unknown ntls command: {sub}")


def run(words):
    if not words:
        raise Fail("No command given.", 1)
    group, sub = words[0].lower(), (words[1].lower() if len(words) > 1 else "")
    rest = words[2:]
    st = load()
    if group == "hsm":
        return cmd_hsm(st, sub, opts(rest))
    if group == "partition":
        return cmd_partition(st, sub, opts(rest))
    if group == "client":
        return cmd_client(st, sub, opts(rest))
    if group == "user":
        return cmd_user(st, sub, opts(rest), rest)
    if group == "ntls":
        return cmd_ntls(st, sub, opts(rest))
    if group == "status" and sub == "date":
        return done("   " + __import__("datetime").datetime.now().strftime("%a %b %d %H:%M:%S %Z %Y"))
    raise Fail(f"Unknown command: {' '.join(words)}", 1)


def main(argv):
    words = argv[1:]
    if not words:
        words = re.split(r"\s+", sys.stdin.read().strip())
    if len(words) == 1 and " " in words[0]:  # `ssh host "partition list"` style single argument
        words = re.split(r"\s+", words[0].strip())
    try:
        return run(words)
    except Fail as exc:
        print(f"Error:  {exc}")
        print()
        return done(code=exc.code, label="Luna Shell execution" if exc.code == 65535 else "Invalid Command")


if __name__ == "__main__":
    sys.exit(main(sys.argv))
