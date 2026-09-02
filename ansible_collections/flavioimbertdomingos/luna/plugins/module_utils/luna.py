# -*- coding: utf-8 -*-
# Copyright (c) 2026 Flavio Domingos
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Appliance-side transport for the flavioimbertdomingos.luna collection.

Two backends expose the same small interface (partitions, policies, users, clients):

* ``RestBackend``   – the Luna Network HSM REST API (``https://<appliance>:8443``).
* ``LunashBackend`` – the LunaSH admin shell over SSH (``ssh admin@<appliance> "partition list"``).

``get_backend(module)`` picks one according to ``transport``: ``rest``, ``lunash`` or ``auto``
(REST first; if the REST service is unreachable, disabled or answers 5xx, fall back to LunaSH
and say so in ``result['transport']``).

Everything here is stdlib + ``ansible.module_utils`` only, so the modules run anywhere Ansible does.
"""

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import json
import os
import re
import shlex
import socket

from ansible.module_utils.urls import open_url

try:
    from urllib.error import HTTPError, URLError
except ImportError:  # Python 2
    from urllib2 import HTTPError, URLError  # pylint: disable=import-error

CONNECTION_ARG_SPEC = dict(
    host=dict(type="str", required=True),
    port=dict(type="int", default=8443),
    username=dict(type="str", default="admin"),
    password=dict(type="str", no_log=True),
    validate_certs=dict(type="bool", default=True),
    ca_path=dict(type="path"),
    transport=dict(type="str", choices=["auto", "rest", "lunash"], default="auto"),
    lunash_command=dict(type="str"),
    ssh_user=dict(type="str", default="admin"),
    ssh_port=dict(type="int", default=22),
    ssh_key_file=dict(type="path"),
    ssh_password=dict(type="str", no_log=True),
    ssh_strict_host_key=dict(type="bool", default=True),
    timeout=dict(type="int", default=30),
)


class LunaError(Exception):
    """Raised for any appliance-side failure; modules turn it into fail_json."""


# --------------------------------------------------------------------------- REST
class RestBackend(object):
    name = "rest"

    def __init__(self, module):
        self.m = module
        p = module.params
        self.base = "https://%s:%d" % (p["host"], p["port"])
        self.cookie = None
        self.hsm_id = None

    # ---- plumbing
    def _call(self, method, path, body=None, ok=(200, 201, 204)):
        headers = {"Accept": "application/json"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        if self.cookie:
            headers["Cookie"] = self.cookie
        try:
            resp = open_url(
                self.base + path,
                method=method,
                data=json.dumps(body).encode() if body is not None else None,
                headers=headers,
                validate_certs=self.m.params["validate_certs"],
                ca_path=self.m.params["ca_path"],
                timeout=self.m.params["timeout"],
                http_agent="ansible-luna",
            )
        except HTTPError as exc:
            text = exc.read().decode(errors="replace") if hasattr(exc, "read") else ""
            raise LunaError("REST %s %s -> HTTP %s %s" % (method, path, exc.code, text.strip()[:300]))
        except (URLError, socket.error, socket.timeout) as exc:  # noqa: UP024
            raise LunaError("REST %s %s failed: %s" % (method, path, exc))
        if resp.status not in ok:
            raise LunaError("REST %s %s -> unexpected HTTP %s" % (method, path, resp.status))
        raw = resp.read()
        set_cookie = resp.headers.get("Set-Cookie")
        if set_cookie:
            self.cookie = set_cookie.split(";", 1)[0]
        return json.loads(raw.decode()) if raw.strip() else {}

    def login(self):
        p = self.m.params
        if not p["password"]:
            raise LunaError("password is required for the REST transport")
        try:
            resp = open_url(
                self.base + "/auth/session",
                method="POST",
                url_username=p["username"],
                url_password=p["password"],
                force_basic_auth=True,
                validate_certs=p["validate_certs"],
                ca_path=p["ca_path"],
                timeout=p["timeout"],
                http_agent="ansible-luna",
            )
        except HTTPError as exc:
            raise LunaError("REST login failed: HTTP %s" % exc.code)
        except (URLError, socket.error, socket.timeout) as exc:  # noqa: UP024
            raise LunaError("REST login failed: %s" % exc)
        set_cookie = resp.headers.get("Set-Cookie")
        if not set_cookie:
            raise LunaError("REST login returned no session cookie")
        self.cookie = set_cookie.split(";", 1)[0]
        hsms = self._call("GET", "/api/lunasa/hsms").get("hsms") or []
        if not hsms:
            raise LunaError("REST API lists no HSM")
        self.hsm_id = str(hsms[0]["id"])
        return self

    def _h(self, path=""):
        return "/api/lunasa/hsms/%s%s" % (self.hsm_id, path)

    # ---- hsm
    def hsm_info(self):
        d = self._call("GET", self._h())
        return {
            "serial": self.hsm_id,
            "label": d.get("label"),
            "model": d.get("model"),
            "firmware": d.get("firmwareVersion"),
            "fips_mode": d.get("fipsModeEnabled"),
            "partitions_allowed": d.get("partitionsAllowed"),
            "partitions_created": d.get("partitionsCreated"),
            "storage": d.get("storageSpace") or {},
            "so_logins_left": d.get("soLoginsLeft"),
        }

    # ---- partitions
    def list_partitions(self):
        out = {}
        for entry in self._call("GET", self._h("/partitions")).get("partitions") or []:
            d = self._call("GET", self._h("/partitions/%s" % entry["id"]))
            sp = d.get("storageSpace") or {}
            out[d.get("label") or entry.get("label")] = {
                "serial": str(d.get("serial") or d.get("id")),
                "size": sp.get("total"),
                "used": sp.get("used"),
                "objects": d.get("objectCount"),
                "state": d.get("state"),
            }
        return out

    def create_partition(self, label, size):
        body = {"label": label}
        if size:
            body["size"] = size
        self._call("POST", self._h("/partitions"), body)

    def delete_partition(self, ref):
        self._call("DELETE", self._h("/partitions/%s" % ref))

    def resize_partition(self, ref, size):
        self._call("PATCH", self._h("/partitions/%s" % ref), {"size": size})

    # ---- policies
    def get_policies(self, scope, partition=None):
        path = self._h("/policies") if scope == "hsm" else self._h("/partitions/%s/policies" % partition)
        out = {}
        for pol in self._call("GET", path).get("policies") or []:
            out[str(pol["id"])] = {"name": pol.get("description"), "value": int(pol["value"]),
                                   "destructive": bool(pol.get("destructive"))}
        return out

    def set_policy(self, scope, partition, policy_id, value, force=False):
        path = self._h("/policies/%s" % policy_id) if scope == "hsm" else \
            self._h("/partitions/%s/policies/%s" % (partition, policy_id))
        self._call("PUT", path, {"value": int(value)})

    # ---- appliance users
    def list_users(self):
        return {u["userName"]: {"roles": sorted(u.get("roles") or []), "status": u.get("status")}
                for u in self._call("GET", "/api/users").get("users") or []}

    def add_user(self, name, roles):
        self._call("POST", "/api/users", {"userName": name, "roles": sorted(roles)})

    def set_user_roles(self, name, roles, current):
        self._call("PUT", "/api/users/%s/roles" % name, {"roles": sorted(roles)})

    def delete_user(self, name):
        self._call("DELETE", "/api/users/%s" % name)

    # ---- NTLS clients
    def list_clients(self):
        out = {}
        for c in self._call("GET", "/api/lunasa/ntls/clients").get("clients") or []:
            if "partitions" not in c:  # some firmware versions only list ids
                c = self._call("GET", "/api/lunasa/ntls/clients/%s" % c["id"])
            out[c.get("clientName") or c["id"]] = {
                "hostname": c.get("hostname"), "ip": c.get("ip"), "partitions": sorted(c.get("partitions") or [])}
        return out

    def register_client(self, name, hostname=None, ip=None):
        body = {"clientName": name}
        if hostname:
            body["hostname"] = hostname
        if ip:
            body["ip"] = ip
        self._call("POST", "/api/lunasa/ntls/clients", body)

    def delete_client(self, name):
        self._call("DELETE", "/api/lunasa/ntls/clients/%s" % name)

    def assign_partition(self, name, partition):
        self._call("POST", "/api/lunasa/ntls/clients/%s/links" % name, {"partition": partition})

    def revoke_partition(self, name, partition):
        self._call("DELETE", "/api/lunasa/ntls/clients/%s/links/%s" % (name, partition))


# --------------------------------------------------------------------------- LunaSH
_TRAILER = re.compile(r"Command Result\s*:\s*(\d+)\s*\((.*?)\)")


class LunashBackend(object):
    name = "lunash"

    def __init__(self, module):
        self.m = module
        self.last_code = None

    def login(self):
        self.run("hsm show")  # cheap connectivity + credentials check
        return self

    # ---- plumbing
    def _argv(self, command):
        p = self.m.params
        if p["lunash_command"]:
            return shlex.split(p["lunash_command"]) + [command]
        argv = ["ssh", "-o", "BatchMode=%s" % ("no" if p["ssh_password"] else "yes"),
                "-o", "StrictHostKeyChecking=%s" % ("yes" if p["ssh_strict_host_key"] else "accept-new"),
                "-o", "ConnectTimeout=%d" % p["timeout"], "-p", str(p["ssh_port"])]
        if p["ssh_key_file"]:
            argv += ["-i", p["ssh_key_file"]]
        argv += ["%s@%s" % (p["ssh_user"], p["host"]), command]
        if p["ssh_password"]:
            argv = ["sshpass", "-e"] + argv
        return argv

    def run(self, command, ok_codes=(0,)):
        """Run one LunaSH command; return its text (without the trailer). Raise LunaError on a non-OK result."""
        env = {"SSHPASS": self.m.params["ssh_password"]} if self.m.params["ssh_password"] else None
        rc, out, err = self.m.run_command(self._argv(command), environ_update=env, use_unsafe_shell=False)
        text = (out or "") + (("\n" + err) if err else "")
        match = _TRAILER.search(text)
        if match is None:
            raise LunaError("LunaSH '%s' produced no 'Command Result' trailer (rc=%s): %s" % (command, rc, text.strip()[:400]))
        code = int(match.group(1))
        self.last_code = code
        body = text[: match.start()].rstrip()
        if code not in ok_codes:
            raise LunaError("LunaSH '%s' failed: %s (%s)" % (command, body.strip()[-400:], match.group(2)))
        return body

    @staticmethod
    def _kv(text, key):
        m = re.search(r"^\s*%s\s*:\s*(.+?)\s*$" % re.escape(key), text, re.M)
        return m.group(1) if m else None

    # ---- hsm
    def hsm_info(self):
        t = self.run("hsm show")

        def as_int(v):
            return int(v) if v and v.isdigit() else None

        total, used = as_int(self._kv(t, "Maximum HSM Storage Space (Bytes)")), as_int(self._kv(t, "Space In Use (Bytes)"))
        return {
            "serial": self._kv(t, "Serial #"),
            "label": self._kv(t, "HSM Label"),
            "model": self._kv(t, "HSM Model"),
            "firmware": self._kv(t, "Firmware"),
            "fips_mode": "NOT in FIPS" not in t and "FIPS" in t,
            "partitions_allowed": as_int(self._kv(t, "Number of partitions allowed")),
            "partitions_created": as_int(self._kv(t, "Number of partitions created")),
            "storage": {"total": total, "used": used, "free": (total - used) if total is not None and used is not None else None},
            "so_logins_left": None,
        }

    # ---- partitions
    _PART_ROW = re.compile(r"^\s*(\d{6,})\s+(\S+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s*$", re.M)

    def list_partitions(self):
        out = {}
        for serial, label, objects, total, used, _free in self._PART_ROW.findall(self.run("partition list")):
            out[label] = {"serial": serial, "size": int(total), "used": int(used), "objects": int(objects), "state": None}
        return out

    def create_partition(self, label, size):
        cmd = "partition create -partition %s" % label
        if size:
            cmd += " -size %d" % size
        self.run(cmd)

    def delete_partition(self, ref):
        self.run("partition delete -partition %s -force" % ref)

    def resize_partition(self, ref, size):
        self.run("partition resize -partition %s -size %d" % (ref, size))

    # ---- policies
    _POL_ROW = re.compile(r"^\s*(.+?)\s{2,}(On|Off|\d+)\s+(\d+)\s+(Yes|No)\s*$", re.M)

    def get_policies(self, scope, partition=None):
        t = self.run("hsm showPolicies" if scope == "hsm" else "partition showPolicies -partition %s" % partition)
        out = {}
        for name, value, code, destructive in self._POL_ROW.findall(t):
            v = {"On": 1, "Off": 0}.get(value)
            out[code] = {"name": name.strip(), "value": int(value) if v is None else v, "destructive": destructive == "Yes"}
        return out

    def set_policy(self, scope, partition, policy_id, value, force=False):
        if scope == "hsm":
            self.run("hsm changePolicy -policy %s -value %d%s" % (policy_id, int(value), " -force" if force else ""))
        else:
            self.run("partition changePolicy -partition %s -policy %s -value %d" % (partition, policy_id, int(value)))

    # ---- users
    def list_users(self):
        out = {}
        for line in self.run("user list").splitlines():
            m = re.match(r"^\s*(\S+)\s+(\S+)\s+(enabled|disabled)\b", line, re.I)
            if m and m.group(1).lower() != "users":
                roles = [] if m.group(2) == "-" else m.group(2).split(",")
                out[m.group(1)] = {"roles": sorted(roles), "status": m.group(3).lower()}
        return out

    def add_user(self, name, roles):
        self.run("user add -userName %s" % name)
        for r in roles:
            self.run("user role add -userName %s -role %s" % (name, r))

    def set_user_roles(self, name, roles, current):
        for r in sorted(set(roles) - set(current)):
            self.run("user role add -userName %s -role %s" % (name, r))
        for r in sorted(set(current) - set(roles)):
            self.run("user role delete -userName %s -role %s" % (name, r))

    def delete_user(self, name):
        self.run("user delete -userName %s -force" % name)

    # ---- clients
    def list_clients(self):
        out = {}
        for name in re.findall(r"registered client\s+\d+\s*:\s*(\S+)", self.run("client list")):
            t = self.run("client show -client %s" % name)
            parts = re.findall(r'"([^"]+)"', self._kv(t, "Partitions") or "")
            out[name] = {"hostname": self._kv(t, "Hostname"), "ip": self._kv(t, "IP"), "partitions": sorted(parts)}
        return out

    def register_client(self, name, hostname=None, ip=None):
        self.run("client register -client %s %s" % (name, "-hostname %s" % hostname if hostname else "-ip %s" % ip))

    def delete_client(self, name):
        self.run("client delete -client %s -force" % name)

    def assign_partition(self, name, partition):
        self.run("client assignPartition -client %s -partition %s" % (name, partition))

    def revoke_partition(self, name, partition):
        self.run("client revokePartition -client %s -partition %s" % (name, partition))


# --------------------------------------------------------------------------- selection
def get_backend(module):
    """Return a logged-in backend according to ``transport``; raise LunaError if none works."""
    t = module.params["transport"]
    if t == "rest":
        return RestBackend(module).login()
    if t == "lunash":
        return LunashBackend(module).login()
    try:
        return RestBackend(module).login()
    except LunaError as exc:
        rest_error = str(exc)
    try:
        b = LunashBackend(module).login()
    except LunaError as exc:
        raise LunaError("REST unavailable (%s) and LunaSH fallback failed (%s)" % (rest_error, exc))
    b.fallback_reason = rest_error
    return b


def finish(module, backend, result):
    """Attach transport info and exit."""
    result["transport"] = backend.name
    reason = getattr(backend, "fallback_reason", None)
    if reason:
        result["fallback_reason"] = reason
        module.warn("REST unavailable, used LunaSH: %s" % reason)
    module.exit_json(**result)


def env_or(value, env_name):
    return value if value is not None else os.environ.get(env_name)
