"""Every module, both transports, against the mock appliance. Each test gets a fresh appliance."""

from __future__ import annotations

import pytest

from ...conftest import LUNACM, conn, mock_env, run_module, state

TRANSPORTS = ["rest", "lunash"]


# --------------------------------------------------------------------- facts
@pytest.mark.parametrize("transport", TRANSPORTS)
def test_facts(mock, transport):
    gather = ["hsm", "partitions", "policies", "partition_policies", "users", "clients"]
    r = run_module("luna_facts", dict(conn(mock, transport), gather=gather), env=mock_env(mock))
    assert not r.get("failed"), r
    f = r["ansible_facts"]["luna"]
    assert r["transport"] == transport
    assert f["hsm"]["serial"] == "151363" and f["hsm"]["firmware"] == "7.8.4"
    assert f["partitions"]["payments-tokenization"]["serial"] == "154438865321"
    assert f["partitions"]["payments-tokenization"]["objects"] == 812
    assert f["policies"]["12"]["name"] == "Allow non-FIPS algorithms" and f["policies"]["12"]["destructive"] is True
    assert f["partition_policies"]["payments-tokenization"]["22"]["value"] == 1
    assert f["users"]["monitor"]["roles"] == ["monitor"]
    assert f["clients"]["app-1"]["partitions"] == ["payments-tokenization"]
    assert f["clients"]["ca-1"]["ip"] == "10.20.30.41"


def test_auto_falls_back_to_lunash_when_rest_is_down(mock):
    import requests

    requests.post(mock + "/mock/scenario/rest-down", verify=False, timeout=5)
    r = run_module("luna_facts", dict(conn(mock, "auto"), gather=["hsm"]), env=mock_env(mock))
    assert not r.get("failed"), r
    assert r["transport"] == "lunash" and "503" in r["fallback_reason"]
    r = run_module("luna_facts", dict(conn(mock, "rest"), gather=["hsm"]), env=mock_env(mock))
    assert r["failed"] and "503" in r["msg"]


def test_bad_password_fails_cleanly(mock):
    r = run_module("luna_facts", dict(conn(mock, "rest"), password="nope"), env=mock_env(mock))
    assert r["failed"] and "401" in r["msg"]


# --------------------------------------------------------------------- partitions
@pytest.mark.parametrize("transport", TRANSPORTS)
def test_partition_lifecycle(mock, transport):
    c = conn(mock, transport)
    e = mock_env(mock)
    # check mode predicts, changes nothing
    r = run_module("luna_partition", dict(c, name="swift-signing", size=2048), check_mode=True, diff=True, env=e)
    assert r["changed"] and "swift-signing" not in state(mock)["partitions"] and r["diff"]["before"] == {}
    # create
    r = run_module("luna_partition", dict(c, name="swift-signing", size=2048), env=e)
    assert r["changed"] and r["partition"]["size"] == 2048 and r["partition"]["serial"]
    # idempotent
    r = run_module("luna_partition", dict(c, name="swift-signing", size=2048), env=e)
    assert not r["changed"]
    # grow
    r = run_module("luna_partition", dict(c, name="swift-signing", size=4096), env=e)
    assert r["changed"] and state(mock)["partitions"]["swift-signing"]["size"] == 4096
    # shrink needs force
    r = run_module("luna_partition", dict(c, name="swift-signing", size=2048), env=e)
    assert r["failed"] and "force" in r["msg"]
    # delete: empty partition needs no force
    r = run_module("luna_partition", dict(c, name="swift-signing", state="absent"), env=e)
    assert r["changed"] and "swift-signing" not in state(mock)["partitions"]
    r = run_module("luna_partition", dict(c, name="swift-signing", state="absent"), env=e)
    assert not r["changed"]


def test_partition_with_objects_refuses_delete_without_force(mock):
    c = conn(mock, "rest")
    r = run_module("luna_partition", dict(c, name="db-tde", state="absent"))
    assert r["failed"] and "12 objects" in r["msg"]
    r = run_module("luna_partition", dict(c, name="db-tde", state="absent", force=True))
    assert r["changed"] and "db-tde" not in state(mock)["partitions"]


# --------------------------------------------------------------------- policies
@pytest.mark.parametrize("transport", TRANSPORTS)
def test_partition_policy(mock, transport):
    c = conn(mock, transport)
    e = mock_env(mock)
    args = dict(c, partition="pki-issuing-ca", policy=22, value="on")
    r = run_module("luna_policy", args, check_mode=True, diff=True, env=e)
    assert r["changed"] and r["diff"] == {"before": {"value": 0}, "after": {"value": 1}}
    assert state(mock)["partitions"]["pki-issuing-ca"]["policies"]["22"]["value"] == 0
    r = run_module("luna_policy", args, env=e)
    assert r["changed"] and r["policy"]["value"] == 1 and r["policy"]["name"] == "Allow activation"
    assert not run_module("luna_policy", args, env=e)["changed"]
    # numeric policy
    r = run_module("luna_policy", dict(c, partition="pki-issuing-ca", policy=20, value=5), env=e)
    assert r["changed"] and state(mock)["partitions"]["pki-issuing-ca"]["policies"]["20"]["value"] == 5


@pytest.mark.parametrize("transport", TRANSPORTS)
def test_destructive_hsm_policy_guard(mock, transport):
    c = conn(mock, transport)
    e = mock_env(mock)
    r = run_module("luna_policy", dict(c, scope="hsm", policy=12, value="on"), env=e)
    assert r["failed"] and "destructive" in r["msg"]
    assert state(mock)["hsm"]["policies"]["12"]["value"] == 0
    r = run_module("luna_policy", dict(c, scope="hsm", policy=12, value="on", allow_destructive=True), env=e)
    assert r["changed"] and state(mock)["hsm"]["policies"]["12"]["value"] == 1
    # non-destructive HSM policy needs no flag
    r = run_module("luna_policy", dict(c, scope="hsm", policy=23, value=1), env=e)
    assert r["changed"]


def test_unknown_policy_lists_known_ids(mock):
    r = run_module("luna_policy", dict(conn(mock, "rest"), partition="db-tde", policy=999, value=1))
    assert r["failed"] and "known ids" in r["msg"]


# --------------------------------------------------------------------- users / roles
@pytest.mark.parametrize("transport", TRANSPORTS)
def test_user_roles(mock, transport):
    c = conn(mock, transport)
    e = mock_env(mock)
    r = run_module("luna_user", dict(c, name="prom", roles=["monitor"]), env=e)
    assert r["changed"] and state(mock)["users"]["prom"]["roles"] == ["monitor"]
    assert not run_module("luna_user", dict(c, name="prom", roles=["monitor"]), env=e)["changed"]
    r = run_module("luna_user", dict(c, name="prom", roles=["monitor", "audit"]), diff=True, env=e)
    assert r["changed"] and state(mock)["users"]["prom"]["roles"] == ["audit", "monitor"]
    assert r["diff"]["before"]["roles"] == ["monitor"]
    r = run_module("luna_user", dict(c, name="prom", roles=["audit"]), env=e)
    assert r["changed"] and state(mock)["users"]["prom"]["roles"] == ["audit"]
    r = run_module("luna_user", dict(c, name="prom", state="absent"), env=e)
    assert r["changed"] and "prom" not in state(mock)["users"]
    assert run_module("luna_user", dict(c, name="admin", state="absent"), env=e)["failed"]


# --------------------------------------------------------------------- clients
@pytest.mark.parametrize("transport", TRANSPORTS)
def test_client_registration(mock, transport):
    c = conn(mock, transport)
    e = mock_env(mock)
    args = dict(c, name="app-3", hostname="app-3.bank.internal", partitions=["payments-tokenization", "db-tde"])
    r = run_module("luna_client", args, check_mode=True, env=e)
    assert r["changed"] and "app-3" not in state(mock)["clients"]
    r = run_module("luna_client", args, env=e)
    assert r["changed"] and sorted(state(mock)["clients"]["app-3"]["partitions"]) == ["db-tde", "payments-tokenization"]
    assert not run_module("luna_client", args, env=e)["changed"]
    # converge: revoke one, keep one
    r = run_module("luna_client", dict(args, partitions=["db-tde"]), env=e)
    assert r["changed"] and state(mock)["clients"]["app-3"]["partitions"] == ["db-tde"]
    # unknown partition is an error, not a silent skip
    r = run_module("luna_client", dict(args, partitions=["nope"]), env=e)
    assert r["failed"] and "unknown partition" in r["msg"]
    r = run_module("luna_client", dict(c, name="app-3", state="absent"), env=e)
    assert r["changed"] and "app-3" not in state(mock)["clients"]


def test_client_needs_address_on_first_registration(mock):
    r = run_module("luna_client", dict(conn(mock, "rest"), name="new", partitions=[]))
    assert r["failed"] and "hostname or ip" in r["msg"]


# --------------------------------------------------------------------- HA groups (LunaCM)
def test_ha_group(mock):
    e = mock_env(mock)
    base = dict(lunacm_command=LUNACM, password="co-password")
    # existing group already matches -> no change
    r = run_module("luna_ha_group", dict(base, label="payments-ha", members=["154438865321", "154438865324"]), env=e)
    assert not r.get("failed"), r
    assert not r["changed"] and r["group"]["serial"] == "1154438865321"
    # add a member, check mode first
    args = dict(base, label="payments-ha", members=["154438865321", "154438865324", "154438865322"])
    r = run_module("luna_ha_group", args, check_mode=True, env=e)
    assert r["changed"] and len(state(mock)["client"]["ha_groups"]["payments-ha"]["members"]) == 2
    r = run_module("luna_ha_group", args, diff=True, env=e)
    assert r["changed"] and sorted(state(mock)["client"]["ha_groups"]["payments-ha"]["members"]) == sorted(args["members"])
    # remove it again
    r = run_module("luna_ha_group", dict(base, label="payments-ha", members=["154438865321", "154438865324"]), env=e)
    assert r["changed"] and state(mock)["client"]["ha_groups"]["payments-ha"]["members"] == ["154438865321", "154438865324"]
    # new group + haonly
    r = run_module("luna_ha_group", dict(base, label="pki-ha", members=["154438865322"], ha_only=True), env=e)
    assert r["changed"] and "pki-ha" in state(mock)["client"]["ha_groups"] and state(mock)["client"]["haonly"] is True
    assert not run_module("luna_ha_group", dict(base, label="pki-ha", members=["154438865322"], ha_only=True), env=e)["changed"]
    r = run_module("luna_ha_group", dict(base, label="pki-ha", state="absent"), env=e)
    assert r["changed"] and "pki-ha" not in state(mock)["client"]["ha_groups"]
    # wrong CO password surfaces the lunacm error, scrubbed
    r = run_module("luna_ha_group", dict(base, password="wrong", label="x-ha", members=["154438865322"]), env=e)
    assert r["failed"] and "CKR_PIN_INCORRECT" in r["msg"] and "wrong" not in r["msg"]


# --------------------------------------------------------------------- backup verification (LunaCM)
def test_backup_verify(mock):
    import requests

    e = mock_env(mock)
    args = dict(lunacm_command=LUNACM, source_slot=0, backup_slot=3, password="co-password", max_age_hours=24)
    r = run_module("luna_backup_verify", args, env=e)
    assert not r.get("failed"), r
    v = r["verification"]
    assert v["ok"] and v["source"]["objects"] == 812 == v["backup"]["objects"] and 5 < v["age_hours"] < 7
    # stale + incomplete
    requests.post(mock + "/mock/scenario/backup-stale", verify=False, timeout=5)
    r = run_module("luna_backup_verify", args, env=e)
    assert r["failed"] and "object count differs" in r["msg"] and "old" in r["msg"]
    assert r["verification"]["ok"] is False and len(r["verification"]["problems"]) == 2
    r = run_module("luna_backup_verify", dict(args, fail_on_problem=False), env=e)
    assert not r.get("failed") and r["verification"]["ok"] is False
    # no backup at all for this partition
    r = run_module("luna_backup_verify", dict(args, source_slot=1, backup_partition="never-backed-up"), env=e)
    assert r["failed"] and "not found" in r["msg"]


# --------------------------------------------------------------------- raw command
def test_command(mock):
    c = conn(mock, "lunash")
    r = run_module("luna_command", dict(c, command="status date", changed=False), env=mock_env(mock))
    assert not r["changed"] and r["result_code"] == 0 and r["stdout"].strip()
    r = run_module("luna_command", dict(c, command="partition delete -partition nope -force"), env=mock_env(mock))
    assert r["failed"] and "does not exist" in r["msg"]
