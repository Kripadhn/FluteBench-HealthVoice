"""The review service: access, the kill switch, recovery, and what a reviewer may do."""

import sqlite3
import threading
import time
from collections import Counter

import pytest
from fastapi.testclient import TestClient

from fluteapp import work
from fluteapp.api import create
from fluteapp.store import MAX_ATTEMPTS, QueueFull, Store
from flutebench.cases import load_cases

READER, DECIDER = "r" * 24, "d" * 24


def auth(token=DECIDER):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "review.sqlite3", hold_seconds=0.2)


@pytest.fixture
def client(store):
    app = create(store, 0, {DECIDER: ("Asha", "reviewer"), READER: ("Ben", "viewer")})
    with TestClient(app) as c:
        yield c


def drafted(client, store, case_id="pa-001") -> dict:
    job = client.post("/api/jobs", json={"case_id": case_id, "request_key": "k" * 8 + case_id},
                      headers=auth()).json()["id"]  # fmt: skip
    assert work.run_one(store, "w")
    return client.get(f"/api/jobs/{job}", headers=auth()).json()


# Access


@pytest.mark.parametrize("path", ["/api/jobs", "/api/cases", "/api/cases/pa-001/audio"])
def test_nothing_is_readable_without_access(client, path):
    assert client.get(path).status_code == 401
    assert client.get(path, headers=auth("wrong")).status_code == 401


def test_a_viewer_cannot_decide(client, store):
    job = drafted(client, store)
    for path, body in (("facts", {"slot": "dose", "why": "x"}), ("close", {"outcome": "accepted"})):
        r = client.post(f"/api/jobs/{job['id']}/{path}", json=body, headers=auth(READER))
        assert r.status_code == 403
    assert client.get("/api/jobs", headers=auth(READER)).status_code == 200


@pytest.mark.parametrize(
    "body",
    [
        {"case_id": "../../etc/passwd", "request_key": "k" * 8},
        {"case_id": "zz-999", "request_key": "k" * 8},
        {"case_id": "pa-001", "request_key": "k" * 8, "transcript": "a real patient"},
        {"case_id": "pa-001'; drop table jobs; --", "request_key": "k" * 8},
    ],
)
def test_only_built_in_cases_are_accepted(client, store, body):
    assert client.post("/api/jobs", json=body, headers=auth()).status_code in (404, 422)
    assert store.jobs() == []


def test_a_path_cannot_leave_the_case_folder(client):
    for bad in ("..%2f..%2fpyproject.toml", "pa-001%2f..%2f.."):
        assert client.get(f"/api/cases/{bad}/audio", headers=auth()).status_code == 404
    assert client.get("/api/cases/pa-001/case.yaml", headers=auth()).status_code == 422


def test_locked_cases_are_not_served():
    assert set(work.cases()) == {c.id for c in load_cases("development")}


def test_a_large_request_is_refused(client):
    r = client.post("/api/jobs", content=b"x" * 20_000, headers=auth())
    assert r.status_code == 413


def test_pages_cannot_run_foreign_code(client):
    policy = client.get("/").headers["content-security-policy"]
    assert "default-src 'none'" in policy and "http" not in policy
    assert "innerHTML" not in client.get("/").text


# What a reviewer may do


def test_open_facts_must_be_settled_before_acceptance(client, store):
    job = drafted(client, store, "pa-012")
    url = f"/api/jobs/{job['id']}"
    refused = client.post(f"{url}/close", json={"outcome": "accepted"}, headers=auth())
    assert refused.status_code == 409
    values = {"prior_mri": "absent", "bladder_symptoms": "absent"}
    while job["open"]:
        slot = job["open"][0]
        body = {"slot": slot, "why": "listened to it"} | (
            {"value": values[slot]} if slot in values else {}
        )
        r = client.post(f"{url}/facts", json=body, headers=auth())
        assert r.status_code == 200, r.text
        job = r.json()
    done = client.post(f"{url}/close", json={"outcome": "accepted"}, headers=auth()).json()
    assert done["result"]["closed"]["who"] == "Asha"
    assert [h["action"] for h in done["history"]][0::len(done["history"]) - 1] == [
        "drafted", "accepted"]  # fmt: skip
    again = client.post(f"{url}/facts", json={"slot": "dose", "why": "x"}, headers=auth())
    assert again.status_code == 409


def test_a_blocked_value_can_be_corrected_but_not_confirmed(client, store):
    job = drafted(client, store, "dc-001")["id"]

    def mix_up(result):  # the medicine being stopped is also written as the new one
        fields = result["packet"]["fields"]
        fields["drug"] = {"value": "ibuprofen", "evidence": fields["stop_drug"]["evidence"]}
        return result | work.describe(work.Packet.model_validate(result["packet"]))

    store.decide(job, "test", "changed", {}, mix_up)
    url = f"/api/jobs/{job}/facts"
    body = {"slot": "drug", "why": "checked"}
    assert client.post(url, json=body, headers=auth()).status_code == 409
    fixed = client.post(url, json=body | {"value": "prednisone"}, headers=auth())
    assert fixed.status_code == 200
    assert "S5" not in [h["rule"] for h in fixed.json()["result"]["hits"]]


def test_every_fact_can_be_traced(client, store):
    job = drafted(client, store)
    body = {"slot": "dose", "value": "250 mg", "why": "heard it"}
    client.post(f"/api/jobs/{job['id']}/facts", json=body, headers=auth())
    rows = client.get(f"/api/jobs/{job['id']}/ledger", headers=auth()).json()
    assert {r["fact_id"].split("/")[1] for r in rows} == set(job["result"]["packet"]["fields"])
    dose = [r for r in rows if r["fact_id"] == "pa-001/dose"]
    assert dose[0]["normalized_value"] == "500 mg" and dose[0]["place"]
    assert dose[-1]["model"] == "person" and dose[-1]["reviewer_decision"]["who"] == "Asha"
    assert all(r["final_value"] == "250 mg" for r in dose)
    assert all(r["fhir_name"] for r in rows)


def test_an_unreadable_correction_is_refused(client, store):
    job = drafted(client, store)
    body = {"slot": "dose", "value": "a lot", "why": "x"}
    r = client.post(f"/api/jobs/{job['id']}/facts", json=body, headers=auth())
    assert r.status_code == 409


def test_the_history_cannot_be_changed(client, store):
    drafted(client, store)
    db = sqlite3.connect(store.path)
    with pytest.raises(sqlite3.DatabaseError):
        db.execute("update history set who = 'someone else'")
    assert store.history_is_intact()
    db.execute("drop trigger history_is_append_only_1")
    db.execute("update history set who = 'someone else'")
    db.commit()
    assert not store.history_is_intact()


# Staying available


def test_the_kill_switch_stops_new_work(client, store, monkeypatch):
    monkeypatch.setenv("FLUTE_STOP", "1")
    r = client.post("/api/jobs", json={"case_id": "pa-001", "request_key": "k" * 8}, headers=auth())
    assert r.status_code == 503
    assert client.get("/readyz").status_code == 503
    assert client.get("/healthz").status_code == 200
    store.add("pa-001", "queued before the stop")
    crew = work.Workers(store, 1)
    crew.start()
    time.sleep(0.5)
    crew.stop()
    assert store.counts() == {"waiting": 1}


def test_a_stopped_worker_loses_nothing_and_repeats_nothing(store):
    job = store.add("pa-001", "one")
    assert store.take("dead")["id"] == job  # this worker never answers again
    assert store.take("other") is None
    time.sleep(0.25)
    assert store.take("other")["id"] == job
    assert store.finish(job, "other", {"action": "pass"})
    assert not store.finish(job, "dead", {"action": "block"})  # it wakes up too late
    assert store.job(job)["result"] == {"action": "pass"}
    assert len(store.history(job)) == 1


def test_a_case_that_keeps_failing_ends_as_failed(store, monkeypatch):
    monkeypatch.setattr(work, "draft", lambda case_id: 1 / 0)
    job = store.add("pa-001", "one")
    for _ in range(MAX_ATTEMPTS):
        assert work.run_one(store, "w")
    assert not work.run_one(store, "w")
    assert (store.job(job)["state"], store.job(job)["error"]) == ("failed", "ZeroDivisionError")


def test_a_missing_model_is_replaced_and_the_switch_is_shown(monkeypatch):
    monkeypatch.setenv("FLUTE_BLOCK", "whisper-small.en")
    result = work.draft("pa-001")
    assert result["switches"] == [{"wanted": "whisper-small.en", "used": "parakeet-tdt-0.6b-v2"}]


def test_a_full_queue_says_so(tmp_path):
    small = Store(tmp_path / "s", max_waiting=2)
    small.add("pa-001", "a")
    small.add("pa-001", "b")
    assert small.add("pa-001", "a")  # the same request again is not new work
    with pytest.raises(QueueFull):
        small.add("pa-001", "c")


def test_many_workers_finish_each_job_once(store):
    ids = [store.add(c, f"{c}-{n}") for n in range(5) for c in ("pa-001", "dc-001", "cn-001")]

    def loop(name):
        while work.run_one(store, name):
            pass

    threads = [threading.Thread(target=loop, args=(f"w{n}",)) for n in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert store.counts() == {"done": 15}
    assert Counter(len(store.history(i)) for i in ids) == {1: 15}


def test_a_backup_can_be_restored(client, store, tmp_path):
    job = drafted(client, store)
    store.backup(tmp_path / "copy.sqlite3")
    restored = Store(tmp_path / "copy.sqlite3")
    assert restored.job(job["id"])["result"] == store.job(job["id"])["result"]
    assert restored.history_is_intact()
