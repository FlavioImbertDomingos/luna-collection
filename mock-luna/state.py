"""The one state shared by the REST mock, the fake LunaSH and the fake LunaCM.

Policy tables are a *subset* of the Luna 7.x HSM/partition policy lists (ids and names taken
from the LunaSH `hsm showPolicies` / `partition showPolicies` reference). Destructive flags
follow the Luna documentation: changing a destructive HSM policy zeroizes the HSM.
Verify against your firmware — `hsm showPolicies` is the source of truth.
"""

from __future__ import annotations

import copy
import datetime as dt

SCENARIOS = {
    "healthy": "Everything is fine.",
    "rest-down": "REST API answers 503 -> modules with transport=auto fall back to LunaSH.",
    "backup-stale": "The payments-tokenization backup is 9 days old and is missing 37 objects.",
    "ntls-down": "NTLS is down.",
}

# id -> (name, default, destructive)
HSM_POLICIES = {
    "6": ("Allow masking", 1, False),
    "7": ("Allow cloning", 1, True),
    "12": ("Allow non-FIPS algorithms", 0, True),
    "15": ("SO can reset partition PIN", 0, True),
    "16": ("Allow network replication", 1, False),
    "21": ("Force user PIN change after set/reset", 1, False),
    "22": ("Allow offboard storage", 1, True),
    "23": ("Allow partition groups", 0, False),
    "25": ("Allow remote PED usage", 0, False),
    "30": ("Allow unmasking", 1, False),
    "33": ("Allow partition re-initialize", 0, False),
    "35": ("Force single domain", 0, True),
    "37": ("Allow M of N", 0, False),
    "39": ("Allow Secure Trusted Channel", 0, False),
    "40": ("Decommission on tamper", 0, True),
    "42": ("Allow Remote Backup", 1, False),
    "46": ("Allow HA mode CGX", 0, False),
    "47": ("Allow SO to change partition PIN", 0, False),
}

PARTITION_POLICIES = {
    "0": ("Allow private key cloning", 1, False),
    "1": ("Allow private key wrapping", 0, False),
    "2": ("Allow private key unwrapping", 1, False),
    "3": ("Allow private key masking", 0, False),
    "4": ("Allow secret key cloning", 1, False),
    "5": ("Allow secret key wrapping", 1, False),
    "6": ("Allow secret key unwrapping", 1, False),
    "7": ("Allow secret key masking", 0, False),
    "10": ("Allow multipurpose keys", 1, False),
    "11": ("Allow changing key attributes", 1, False),
    "15": ("Ignore failed challenge responses", 1, False),
    "16": ("Operate without RSA blinding", 1, False),
    "17": ("Allow signing with non-local keys", 1, False),
    "18": ("Allow raw RSA operations", 1, False),
    "20": ("Max failed user logins allowed", 10, False),
    "21": ("Allow high availability recovery", 1, False),
    "22": ("Allow activation", 0, False),
    "23": ("Allow auto-activation", 0, False),
    "25": ("Minimum pin length (inverted: 255 - min)", 248, False),
    "26": ("Maximum pin length", 255, False),
    "28": ("Allow Key Management Functions", 1, False),
    "29": ("Perform RSA signing without confirmation", 1, False),
    "31": ("Allow private key unmasking", 1, False),
    "32": ("Allow secret key unmasking", 1, False),
    "33": ("Allow RSA PKCS mechanism", 1, False),
    "34": ("Allow CBC-PAD (un)wrap of non-extractable objects", 1, False),
    "39": ("Allow Start/End date attributes", 0, False),
}


def _table(spec):
    return {k: {"name": n, "value": d, "destructive": x} for k, (n, d, x) in spec.items()}


def _ago(**kw):
    return (dt.datetime.now(dt.UTC) - dt.timedelta(**kw)).strftime("%Y-%m-%dT%H:%M:%SZ")


def fresh_state(scenario: str = "healthy") -> dict:
    part_defaults = _table(PARTITION_POLICIES)

    def part(serial, size, used, objects, **policy_overrides):
        pols = copy.deepcopy(part_defaults)
        for k, v in policy_overrides.items():
            pols[k]["value"] = v
        return {"serial": serial, "size": size, "used": used, "objects": objects, "initialized": True, "policies": pols}

    return {
        "scenario": scenario,
        "next_serial": 154438865330,
        "hsm": {
            "serial": "151363",
            "label": "mock-luna-01",
            "model": "Luna K7",
            "firmware": "7.8.4",
            "partitions_allowed": 20,
            "storage_total": 16_252_928,
            "policies": _table(HSM_POLICIES),
        },
        "partition_policy_defaults": part_defaults,
        "partitions": {
            "payments-tokenization": part("154438865321", 4_194_304, 1_761_607, 812, **{"22": 1, "23": 1}),
            "pki-issuing-ca": part("154438865322", 2_097_152, 377_487, 41),
            "db-tde": part("154438865323", 1_048_576, 73_400, 12),
        },
        "users": {
            "admin": {"roles": ["admin"], "status": "enabled"},
            "operator": {"roles": ["operator"], "status": "enabled"},
            "monitor": {"roles": ["monitor"], "status": "enabled"},
        },
        "clients": {
            "app-1": {
                "hostname": "app-1.bank.internal",
                "ip": None,
                "partitions": ["payments-tokenization"],
                "fingerprint": "SHA256:ab12",
            },
            "app-2": {
                "hostname": "app-2.bank.internal",
                "ip": None,
                "partitions": ["payments-tokenization"],
                "fingerprint": "SHA256:cd34",
            },
            "ca-1": {
                "hostname": None,
                "ip": "10.20.30.41",
                "partitions": ["pki-issuing-ca"],
                "fingerprint": "SHA256:ef56",
            },
        },
        "ntls": {"status": "up"},
        # --- the *client side* world LunaCM sees: slots, HA groups, backups on a Backup HSM (G7) in slot 3
        "client": {
            "slots": {
                "0": {"label": "payments-tokenization", "serial": "154438865321", "kind": "partition", "objects": 812},
                "1": {
                    "label": "payments-tokenization",
                    "serial": "154438865324",
                    "kind": "partition",
                    "objects": 812,
                    "note": "same partition on the second appliance (mock-luna-02)",
                },
                "2": {"label": "pki-issuing-ca", "serial": "154438865322", "kind": "partition", "objects": 41},
                "3": {"label": "backup-g7", "serial": "700123", "kind": "backup", "objects": 0},
            },
            "ha_groups": {
                "payments-ha": {"serial": "1154438865321", "members": ["154438865321", "154438865324"], "haonly": True},
            },
            "backups": {
                "700123": {
                    "payments-tokenization": {
                        "source_serial": "154438865321",
                        "objects": 812,
                        "timestamp": _ago(hours=6),
                    },
                    "pki-issuing-ca": {"source_serial": "154438865322", "objects": 41, "timestamp": _ago(days=2)},
                }
            },
        },
    }
