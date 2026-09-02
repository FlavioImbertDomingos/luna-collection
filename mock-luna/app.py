"""A pretend, *stateful* Thales Luna Network HSM appliance.

Same REST paths, auth flow and JSON field names as the Thales REST API (the read side is
the same shape luna-exporter scrapes), plus the write side the Ansible collection needs:
partitions, policies, appliance users/roles, NTLS client registration.

The fake LunaSH (`lunash.py`) and fake LunaCM (`lunacm.py`) shells read and write the very
same state through `/mock/state`, so whatever transport a module picks, it sees one appliance.

Scenarios break things on purpose:

    curl -X POST localhost:8443/mock/scenario/rest-down      # REST 503s -> modules fall back to LunaSH
    curl -X POST localhost:8443/mock/scenario/backup-stale   # yesterday's backup is missing objects
    curl -X POST localhost:8443/mock/scenario/healthy

This is NOT a security product. It exists so the collection can be developed, demoed and
tested without a $30k box on your desk.
"""

from __future__ import annotations

import base64
import copy
import datetime as dt
import logging
import os
import random
import threading

from flask import Flask, Response, jsonify, request
from state import SCENARIOS, fresh_state

log = logging.getLogger("mock-luna")
app = Flask(__name__)

USERNAME = os.environ.get("MOCK_USERNAME", "admin")
PASSWORD = os.environ.get("MOCK_PASSWORD", "PASSWORD")

_lock = threading.RLock()
_sessions: set[str] = set()
STATE: dict = fresh_state(os.environ.get("MOCK_SCENARIO", "healthy"))


def hsm_id() -> str:
    return STATE["hsm"]["serial"]


# ------------------------------------------------------------------ auth + scenario gates
def _authorised() -> bool:
    cookie = request.cookies.get("SESSION")
    return bool(cookie and cookie in _sessions)


@app.before_request
def gate():
    if request.path.startswith("/mock/") or request.path == "/auth/session":
        return None
    if STATE["scenario"] == "rest-down":
        return jsonify({"error": "service unavailable"}), 503
    if not _authorised():
        return jsonify({"error": "authentication required"}), 401
    return None


@app.post("/auth/session")
def login():
    header = request.headers.get("Authorization", "")
    if not header.startswith("Basic "):
        return jsonify({"error": "basic auth required"}), 401
    try:
        user, _, pw = base64.b64decode(header[6:]).decode().partition(":")
    except Exception:  # noqa: BLE001
        return jsonify({"error": "bad header"}), 400
    if (user, pw) != (USERNAME, PASSWORD):
        return jsonify({"error": "bad credentials"}), 401
    if user not in STATE["users"]:
        return jsonify({"error": "unknown appliance user"}), 401
    token = f"sess-{random.getrandbits(64):x}"
    with _lock:
        _sessions.add(token)
    resp = jsonify({"status": "ok"})
    resp.set_cookie("SESSION", token, httponly=True)
    return resp


# ------------------------------------------------------------------ HSM
@app.get("/api/lunasa/hsms")
def hsms():
    return jsonify({"hsms": [{"id": hsm_id(), "url": f"/api/lunasa/hsms/{hsm_id()}"}]})


@app.get("/api/lunasa/hsms/<hid>")
def hsm(hid):
    if hid != hsm_id():
        return jsonify({"error": "no such hsm"}), 404
    h = STATE["hsm"]
    parts = STATE["partitions"]
    used = sum(p["used"] for p in parts.values())
    base = f"/api/lunasa/hsms/{hid}"
    return jsonify(
        {
            "label": h["label"],
            "model": h["model"],
            "firmwareVersion": h["firmware"],
            "state": "initialized",
            "fipsModeEnabled": h["policies"]["12"]["value"] == 0,
            "authenticationMethod": "password",
            "soLoginsLeft": 3,
            "partitionsAllowed": h["partitions_allowed"],
            "partitionsCreated": len(parts),
            "storageSpace": {"total": h["storage_total"], "used": used, "free": h["storage_total"] - used},
            "partitions": f"{base}/partitions",
            "policies": f"{base}/policies",
            "tamper": f"{base}/tamper",
        }
    )


@app.get("/api/lunasa/hsms/<hid>/policies")
def hsm_policies(hid):
    return jsonify(
        {
            "policies": [
                _policy_json(k, v) for k, v in sorted(STATE["hsm"]["policies"].items(), key=lambda kv: int(kv[0]))
            ]
        }
    )


@app.get("/api/lunasa/hsms/<hid>/policies/<pid>")
def hsm_policy(hid, pid):
    pol = STATE["hsm"]["policies"].get(pid)
    if not pol:
        return jsonify({"error": "no such policy"}), 404
    return jsonify(_policy_json(pid, pol))


@app.put("/api/lunasa/hsms/<hid>/policies/<pid>")
def hsm_policy_set(hid, pid):
    return _set_policy(STATE["hsm"]["policies"], pid, request.get_json(silent=True) or {})


def _policy_json(pid, pol):
    return {"id": int(pid), "description": pol["name"], "value": pol["value"], "destructive": pol["destructive"]}


def _set_policy(table, pid, body):
    pol = table.get(pid)
    if not pol:
        return jsonify({"error": "no such policy"}), 404
    if "value" not in body:
        return jsonify({"error": "value required"}), 400
    with _lock:
        pol["value"] = int(body["value"])
    return jsonify(_policy_json(pid, pol))


# ------------------------------------------------------------------ partitions
def _part_json(label, p):
    return {
        "id": p["serial"],
        "serial": p["serial"],
        "label": label,
        "state": "initialized" if p["initialized"] else "uninitialized",
        "objectCount": p["objects"],
        "storageSpace": {"total": p["size"], "used": p["used"], "free": p["size"] - p["used"]},
        "policies": f"/api/lunasa/hsms/{hsm_id()}/partitions/{p['serial']}/policies",
    }


def _find_partition(ref):
    for label, p in STATE["partitions"].items():
        if ref in (label, p["serial"]):
            return label, p
    return None, None


@app.get("/api/lunasa/hsms/<hid>/partitions")
def partitions(hid):
    return jsonify(
        {
            "partitions": [
                {"id": p["serial"], "label": label, "url": f"/api/lunasa/hsms/{hid}/partitions/{p['serial']}"}
                for label, p in STATE["partitions"].items()
            ]
        }
    )


@app.post("/api/lunasa/hsms/<hid>/partitions")
def partition_create(hid):
    body = request.get_json(silent=True) or {}
    label = body.get("label")
    if not label:
        return jsonify({"error": "label required"}), 400
    if label in STATE["partitions"]:
        return jsonify({"error": "partition already exists"}), 409
    if len(STATE["partitions"]) >= STATE["hsm"]["partitions_allowed"]:
        return jsonify({"error": "partition limit reached"}), 409
    with _lock:
        p = _new_partition(int(body.get("size") or 1_048_576))
        STATE["partitions"][label] = p
    return jsonify(_part_json(label, p)), 201


def _new_partition(size):
    STATE["next_serial"] += 1
    return {
        "serial": str(STATE["next_serial"]),
        "size": size,
        "used": 0,
        "objects": 0,
        "initialized": False,
        "policies": copy.deepcopy(STATE["partition_policy_defaults"]),
    }


@app.get("/api/lunasa/hsms/<hid>/partitions/<ref>")
def partition(hid, ref):
    label, p = _find_partition(ref)
    if not p:
        return jsonify({"error": "no such partition"}), 404
    return jsonify(_part_json(label, p))


@app.patch("/api/lunasa/hsms/<hid>/partitions/<ref>")
def partition_resize(hid, ref):
    label, p = _find_partition(ref)
    if not p:
        return jsonify({"error": "no such partition"}), 404
    body = request.get_json(silent=True) or {}
    if "size" in body:
        if int(body["size"]) < p["used"]:
            return jsonify({"error": "cannot shrink below used storage"}), 409
        with _lock:
            p["size"] = int(body["size"])
    return jsonify(_part_json(label, p))


@app.delete("/api/lunasa/hsms/<hid>/partitions/<ref>")
def partition_delete(hid, ref):
    label, p = _find_partition(ref)
    if not p:
        return jsonify({"error": "no such partition"}), 404
    with _lock:
        del STATE["partitions"][label]
        for c in STATE["clients"].values():
            c["partitions"] = [x for x in c["partitions"] if x != label]
    return Response(status=204)


@app.get("/api/lunasa/hsms/<hid>/partitions/<ref>/policies")
def partition_policies(hid, ref):
    _, p = _find_partition(ref)
    if not p:
        return jsonify({"error": "no such partition"}), 404
    return jsonify(
        {"policies": [_policy_json(k, v) for k, v in sorted(p["policies"].items(), key=lambda kv: int(kv[0]))]}
    )


@app.put("/api/lunasa/hsms/<hid>/partitions/<ref>/policies/<pid>")
def partition_policy_set(hid, ref, pid):
    _, p = _find_partition(ref)
    if not p:
        return jsonify({"error": "no such partition"}), 404
    return _set_policy(p["policies"], pid, request.get_json(silent=True) or {})


# ------------------------------------------------------------------ appliance users
def _user_json(name, u):
    return {"userName": name, "roles": sorted(u["roles"]), "status": u.get("status", "enabled")}


@app.get("/api/users")
def users():
    return jsonify({"users": [_user_json(n, u) for n, u in STATE["users"].items()]})


@app.post("/api/users")
def user_add():
    body = request.get_json(silent=True) or {}
    name = body.get("userName")
    if not name:
        return jsonify({"error": "userName required"}), 400
    if name in STATE["users"]:
        return jsonify({"error": "user exists"}), 409
    with _lock:
        STATE["users"][name] = {"roles": sorted(set(body.get("roles") or [])), "status": "enabled"}
    return jsonify(_user_json(name, STATE["users"][name])), 201


@app.get("/api/users/<name>")
def user_get(name):
    u = STATE["users"].get(name)
    if not u:
        return jsonify({"error": "no such user"}), 404
    return jsonify(_user_json(name, u))


@app.put("/api/users/<name>/roles")
def user_roles_set(name):
    u = STATE["users"].get(name)
    if not u:
        return jsonify({"error": "no such user"}), 404
    body = request.get_json(silent=True) or {}
    with _lock:
        u["roles"] = sorted(set(body.get("roles") or []))
    return jsonify(_user_json(name, u))


@app.delete("/api/users/<name>")
def user_delete(name):
    if name not in STATE["users"]:
        return jsonify({"error": "no such user"}), 404
    if name == "admin":
        return jsonify({"error": "cannot delete admin"}), 409
    with _lock:
        del STATE["users"][name]
    return Response(status=204)


# ------------------------------------------------------------------ NTLS clients
def _client_json(name, c):
    return {
        "id": name,
        "clientName": name,
        "hostname": c.get("hostname"),
        "ip": c.get("ip"),
        "partitions": sorted(c["partitions"]),
        "certificateFingerprint": c.get("fingerprint"),
    }


@app.get("/api/lunasa/ntls")
def ntls():
    return jsonify(
        {
            "operationalStatus": STATE["ntls"]["status"],
            "connectedClients": len(STATE["clients"]),
            "clients": "/api/lunasa/ntls/clients",
        }
    )


@app.get("/api/lunasa/ntls/clients")
def clients():
    return jsonify({"clients": [_client_json(n, c) for n, c in STATE["clients"].items()]})


@app.post("/api/lunasa/ntls/clients")
def client_register():
    body = request.get_json(silent=True) or {}
    name = body.get("clientName")
    if not name:
        return jsonify({"error": "clientName required"}), 400
    if name in STATE["clients"]:
        return jsonify({"error": "client exists"}), 409
    if not (body.get("hostname") or body.get("ip")):
        return jsonify({"error": "hostname or ip required"}), 400
    with _lock:
        STATE["clients"][name] = {
            "hostname": body.get("hostname"),
            "ip": body.get("ip"),
            "partitions": [],
            "fingerprint": body.get("certificateFingerprint"),
        }
    return jsonify(_client_json(name, STATE["clients"][name])), 201


@app.get("/api/lunasa/ntls/clients/<name>")
def client_get(name):
    c = STATE["clients"].get(name)
    if not c:
        return jsonify({"error": "no such client"}), 404
    return jsonify(_client_json(name, c))


@app.delete("/api/lunasa/ntls/clients/<name>")
def client_delete(name):
    if name not in STATE["clients"]:
        return jsonify({"error": "no such client"}), 404
    with _lock:
        del STATE["clients"][name]
    return Response(status=204)


@app.post("/api/lunasa/ntls/clients/<name>/links")
def client_assign(name):
    c = STATE["clients"].get(name)
    if not c:
        return jsonify({"error": "no such client"}), 404
    body = request.get_json(silent=True) or {}
    part = body.get("partition")
    if part not in STATE["partitions"]:
        return jsonify({"error": "no such partition"}), 404
    with _lock:
        if part not in c["partitions"]:
            c["partitions"].append(part)
    return jsonify(_client_json(name, c)), 201


@app.delete("/api/lunasa/ntls/clients/<name>/links/<part>")
def client_revoke(name, part):
    c = STATE["clients"].get(name)
    if not c:
        return jsonify({"error": "no such client"}), 404
    with _lock:
        c["partitions"] = [x for x in c["partitions"] if x != part]
    return Response(status=204)


# ------------------------------------------------------------------ mock controls (no auth)
@app.get("/mock/health")
def health():
    return Response("ok\n", mimetype="text/plain")


@app.get("/mock/state")
def get_state():
    with _lock:
        return jsonify(STATE)


@app.put("/mock/state")
def put_state():
    body = request.get_json(force=True)
    with _lock:
        STATE.clear()
        STATE.update(body)
    return jsonify({"status": "ok"})


@app.post("/mock/reset")
def reset():
    with _lock:
        keep = STATE["scenario"]
        STATE.clear()
        STATE.update(fresh_state(keep))
    return jsonify({"status": "reset", "scenario": keep})


@app.get("/mock/scenario")
def get_scenario():
    return jsonify({"scenario": STATE["scenario"], "available": SCENARIOS})


@app.post("/mock/scenario/<name>")
def set_scenario(name):
    if name not in SCENARIOS:
        return jsonify({"error": f"unknown scenario {name!r}", "available": list(SCENARIOS)}), 400
    with _lock:
        STATE["scenario"] = name
        _apply_scenario(name)
    log.info("scenario switched to %s", name)
    return jsonify({"scenario": name, "description": SCENARIOS[name]})


def _apply_scenario(name):
    """Scenarios that change data (rather than behaviour) are applied once, here."""
    client = STATE["client"]
    bk = client["backups"]["700123"].get("payments-tokenization")
    if bk:
        src = STATE["partitions"]["payments-tokenization"]
        if name == "backup-stale":
            bk["objects"] = src["objects"] - 37
            bk["timestamp"] = (dt.datetime.now(dt.UTC) - dt.timedelta(days=9)).strftime("%Y-%m-%dT%H:%M:%SZ")
        elif name == "healthy":
            bk["objects"] = src["objects"]
            bk["timestamp"] = (dt.datetime.now(dt.UTC) - dt.timedelta(hours=6)).strftime("%Y-%m-%dT%H:%M:%SZ")
    STATE["ntls"]["status"] = "down" if name == "ntls-down" else "up"


def self_signed(cn="mock-luna", days=825):
    """Write a throwaway self-signed cert+key (the real appliance also ships a self-signed cert)."""
    import tempfile

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    now = dt.datetime.now(dt.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=days))
        .add_extension(
            x509.SubjectAlternativeName(
                [
                    x509.DNSName(cn),
                    x509.DNSName("localhost"),
                    x509.IPAddress(__import__("ipaddress").ip_address("127.0.0.1")),
                ]
            ),
            False,
        )
        .sign(key, hashes.SHA256())
    )
    d = tempfile.mkdtemp(prefix="mock-luna-")
    cert_path, key_path = os.path.join(d, "cert.pem"), os.path.join(d, "key.pem")
    with open(cert_path, "wb") as f:
        f.write(cert.public_bytes(serialization.Encoding.PEM))
    with open(key_path, "wb") as f:
        f.write(
            key.private_bytes(
                serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()
            )
        )
    return cert_path, key_path


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    port = int(os.environ.get("MOCK_PORT", "8443"))
    tls = os.environ.get("MOCK_TLS", "1") != "0"
    log.info(
        "mock Luna appliance listening on %s://0.0.0.0:%d, scenario=%s",
        "https" if tls else "http",
        port,
        STATE["scenario"],
    )
    app.run(host="0.0.0.0", port=port, threaded=True, ssl_context=self_signed() if tls else None)  # noqa: S104


if __name__ == "__main__":
    main()
