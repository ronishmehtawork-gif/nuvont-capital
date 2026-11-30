"""Mobile push channel (Firebase topics): when it is silent, what it sends, how it retries, and that nothing secret is ever
written down. Firebase and Google are replaced by fakes, so nothing here touches the network."""
import base64
import copy
import json
import re
from datetime import datetime, timedelta

import pytest
import requests

from radar import diag, flows, market_job
from radar import run as radar_run
from radar import push as push_mod
from radar import state as st
from radar.models import ALERT_EVENTS, company_ids
from radar.push import MAX_TRIES, TOPIC_FILINGS, TOPIC_FLOWS, Push, inr_cr
from radar.run import IST
from radar.site import build_companies

NOW = datetime(2026, 11, 27, 19, 30, tzinfo=IST)
SECRET = "SECRETKEYMATERIAL-do-not-leak"
ACCOUNT = {"type": "service_account", "project_id": "nuvont-app", "private_key_id": "kid123",
           "private_key": f"-----BEGIN PRIVATE KEY-----\n{SECRET}\n-----END PRIVATE KEY-----\n",
           "client_email": "push@nuvont-app.iam.gserviceaccount.com", "client_id": "1234567890"}
ACCOUNT_JSON = json.dumps(ACCOUNT)
TOKEN = "ya29.fake-access-token-value"
SITE = "https://owner.github.io/nuvont-capital/"


class Resp:
    def __init__(self, status, body):
        self.status_code, self._body = status, body

    def json(self):
        if self._body is None:
            raise ValueError("no json")
        return self._body


OK = (200, {"name": "projects/nuvont-app/messages/0:1700000000000000%abc"})


def fcm_error(status, code, detail=None):
    body = {"error": {"code": status, "message": "boom", "status": code}}
    if detail:
        body["error"]["details"] = [{"@type": "type.googleapis.com/google.firebase.fcm.v1.FcmError", "errorCode": detail}]
    return status, body


class FakeFCM:
    """Stands in for requests.Session. script(call) returns (status, body) or raises."""

    def __init__(self, script=None):
        self.calls = []
        self.script = script or (lambda call: OK)

    def post(self, url, json=None, headers=None, timeout=None):
        call = {"url": url, "json": json, "headers": headers or {}}
        self.calls.append(call)
        status, body = self.script(call)
        return Resp(status, body)

    @property
    def messages(self):
        return [c["json"]["message"] for c in self.calls]


class FakeToken:
    def __init__(self):
        self.mints = []

    def get(self, force=False):
        self.mints.append(force)
        return TOKEN


class FakeTG:
    enabled = True

    def __init__(self):
        self.admin = []

    def send_admin(self, text):
        self.admin.append(text)


def client(fcm=None, token=None, **kw):
    kw.setdefault("pause", 0)
    return Push(ACCOUNT_JSON, session=fcm or FakeFCM(), token_source=token or FakeToken(), **kw)


def entry(company="Example Industries Limited", event="drhp_filed", first_seen=None, **kw):
    base = {"company": company, "event": event, "segment": "sme", "exchange": "BSE SME", "filed_on": "2026-11-27",
            "first_seen": (first_seen or NOW - timedelta(hours=1)) if isinstance(first_seen, str)
            else (first_seen or NOW - timedelta(hours=1)).isoformat(timespec="seconds"),
            "sources": {"chittorgarh": "https://chit.test/example"}, "official_url": "", "documents": [],
            "info": {"sector": "Engineering", "bankers": "Example Capital Private Limited, Second Bankers Limited"},
            "message_id": 5, "alerted": True, "baseline": False}
    base.update(kw)
    return base


def state_with(*entries, since=NOW - timedelta(hours=6)):
    state = st.empty_state()
    for e in entries:
        state["seen"][f"{e['company'].lower()}|{e['event']}"] = e
    if since is not None:
        state["push"] = {"since": since.isoformat(timespec="seconds")}
    return state


def many(n, **kw):
    return [entry(f"Company {i:02d} Limited", first_seen=NOW - timedelta(hours=2, minutes=n - i), **kw) for i in range(n)]


def page(*rows):
    return {"asof": rows[-1]["d"], "updated": "x", "days": list(rows), "all": None}


def day(d, fn=-1234.4, dn=2345.6):
    return {"d": d, "fb": 0, "fs": 0, "fn": fn, "db": 0, "ds": 0, "dn": dn}


# ---------------------------------------------------------------- switched off -------------------------------------

def test_without_a_secret_it_does_nothing_at_all():
    fcm = FakeFCM()
    p = Push("", session=fcm)
    state = state_with(*many(3))
    before = copy.deepcopy(state)
    calls = []
    assert p.deliver_filings(state, NOW, SITE, checkpoint=lambda: calls.append(1)) == {"configured": False}
    assert p.deliver_flows(state, page(day("2026-11-27")), NOW, checkpoint=lambda: calls.append(1)) == {"configured": False}
    assert state == before and not calls and not fcm.calls and not p.configured


def test_a_state_never_gains_push_fields_while_it_is_off():
    state = st.empty_state()
    Push("").deliver_filings(state, NOW)
    Push("").deliver_flows(state, page(day("2026-11-27")), NOW)
    assert "push" not in state


@pytest.mark.parametrize("raw", ["not json", "[]", "{}", json.dumps({**ACCOUNT, "type": "authorized_user"}),
                                 json.dumps({k: v for k, v in ACCOUNT.items() if k != "private_key"}),
                                 json.dumps({**ACCOUNT, "project_id": "BAD PROJECT!"}), "!!!not-base64!!!"])
def test_a_secret_that_is_not_a_service_account_key_is_a_quiet_error_not_a_crash(raw):
    p = Push(raw, session=FakeFCM())
    assert not p.configured
    info = p.deliver_filings(st.empty_state(), NOW)
    assert info == {"configured": False, "error": "bad_service_account"}
    assert raw.strip()[:12] not in json.dumps(info) or raw.strip()[:12] in ("[]", "{}")


def test_the_key_may_also_be_given_as_base64_of_the_json():
    assert Push(base64.b64encode(ACCOUNT_JSON.encode()).decode()).configured


def test_from_env_reads_only_the_one_secret():
    assert Push.from_env({"FCM_SERVICE_ACCOUNT_JSON": ACCOUNT_JSON}).configured
    assert not Push.from_env({}).configured


# ---------------------------------------------------------------- which filings go out -----------------------------

def test_a_new_alerted_filing_is_sent_once_to_the_filings_topic_and_never_again():
    fcm = FakeFCM()
    p, state = client(fcm), state_with(entry())
    info = p.deliver_filings(state, NOW, SITE)
    assert info["filings"] == {"eligible": 1, "sent": 1}
    assert [m["topic"] for m in fcm.messages] == [TOPIC_FILINGS]
    assert next(iter(state["seen"].values()))["push"] == "sent"
    again = p.deliver_filings(state, NOW + timedelta(hours=1), SITE)
    assert again["filings"] == {"eligible": 0, "sent": 0} and len(fcm.calls) == 1


@pytest.mark.parametrize("change", [
    {"baseline": True}, {"backfill": True}, {"alerted": False}, {"event": "something_else"},
    {"first_seen": (NOW - timedelta(hours=25)).isoformat(timespec="seconds")},
    {"first_seen": (NOW - timedelta(hours=9)).isoformat(timespec="seconds")},  # before push was switched on (6 h ago)
    {"first_seen": "not a date"}, {"push": "sent"}, {"push": "gave_up"}])
def test_only_fresh_alerted_new_filings_are_sent(change):
    fcm = FakeFCM()
    client(fcm).deliver_filings(state_with(entry(**change)), NOW, SITE)
    assert not fcm.calls


def test_switching_push_on_never_sends_yesterdays_news():
    fcm = FakeFCM()
    state = state_with(*many(3), since=None)  # push has never run
    info = client(fcm).deliver_filings(state, NOW, SITE)
    assert info["filings"]["eligible"] == 0 and not fcm.calls
    assert state["push"]["since"] == NOW.isoformat(timespec="seconds")  # remembered, so the next run sends only what is new


def test_every_alert_event_is_covered_with_its_own_title():
    titles = set()
    for event in sorted(ALERT_EVENTS):
        title, body, data, _ = push_mod.filing_message(entry(event=event), "example")
        assert data["event"] == event and event in push_mod.TITLES
        titles.add(title)
    assert len(titles) == len(ALERT_EVENTS)


def test_five_go_one_by_one_and_the_rest_in_one_digest_oldest_first():
    fcm = FakeFCM()
    state = state_with(*many(8))
    info = client(fcm).deliver_filings(state, NOW, SITE)
    assert info["filings"] == {"eligible": 8, "sent": 8, "digest": 1}
    kinds = [m["data"]["type"] for m in fcm.messages]
    assert kinds == ["filing"] * 5 + ["filings_digest"]
    assert [m["data"]["company"] for m in fcm.messages[:5]] == [f"Company {i:02d} Limited" for i in range(5)]
    digest = fcm.messages[-1]
    assert digest["notification"]["title"] == "3 more new filings" and digest["data"]["count"] == "3"
    assert digest["notification"]["body"] == "Company 05 Limited, Company 06 Limited, Company 07 Limited"
    assert all(e["push"] == "sent" for e in state["seen"].values())


def test_a_single_overflow_is_still_a_digest_so_the_cap_is_never_exceeded():
    fcm = FakeFCM()
    client(fcm).deliver_filings(state_with(*many(6)), NOW, SITE)
    assert len(fcm.calls) == 6 and fcm.messages[-1]["notification"]["title"] == "1 more new filing"


def test_the_digest_names_only_the_first_three_and_counts_the_rest():
    fcm = FakeFCM()
    client(fcm).deliver_filings(state_with(*many(12)), NOW, SITE)
    d = fcm.messages[-1]
    assert d["notification"]["title"] == "7 more new filings"
    assert d["notification"]["body"].endswith("and 4 more")


def test_progress_is_saved_after_every_send_so_a_killed_run_cannot_repeat_an_alert():
    seen_at_save = []
    state = state_with(*many(3))

    def checkpoint():
        seen_at_save.append(sum(1 for e in state["seen"].values() if e.get("push") == "sent"))

    client().deliver_filings(state, NOW, SITE, checkpoint=checkpoint)
    assert seen_at_save == [1, 2, 3]


def test_a_run_killed_between_a_send_and_its_save_repeats_only_that_one_and_the_phone_collapses_it():
    fcm = FakeFCM()
    state = state_with(*many(3))
    saved, n = {}, {"n": 0}

    def checkpoint():  # the save step: the second save never happens because the process is killed first
        n["n"] += 1
        if n["n"] == 2:
            raise KeyboardInterrupt
        saved["state"] = copy.deepcopy(state)
    with pytest.raises(KeyboardInterrupt):
        client(fcm).deliver_filings(state, NOW, SITE, checkpoint=checkpoint)
    client(fcm).deliver_filings(saved["state"], NOW + timedelta(minutes=30), SITE)
    assert [m["data"]["company"] for m in fcm.messages] == ["Company 00 Limited", "Company 01 Limited",
                                                           "Company 01 Limited", "Company 02 Limited"]
    twice = [m["apns"]["headers"]["apns-collapse-id"] for m in fcm.messages if m["data"]["company"] == "Company 01 Limited"]
    assert twice[0] == twice[1]  # the same collapse id, so iOS shows one banner


# ---------------------------------------------------------------- failures ----------------------------------------

def test_a_temporary_firebase_problem_is_retried_next_run_then_given_up_after_six_tries():
    fcm = FakeFCM(lambda c: fcm_error(503, "UNAVAILABLE"))
    state = state_with(entry())
    p = client(fcm)
    for i in range(MAX_TRIES):
        p.deliver_filings(state, NOW + timedelta(minutes=i), SITE)
    e = next(iter(state["seen"].values()))
    assert e["push"] == "gave_up" and len(fcm.calls) == MAX_TRIES
    p.deliver_filings(state, NOW + timedelta(hours=2), SITE)
    assert len(fcm.calls) == MAX_TRIES  # never tried again


def test_one_temporary_failure_stops_the_run_but_the_next_run_delivers_everything_in_order():
    answers = iter([fcm_error(503, "UNAVAILABLE")] + [OK] * 10)
    fcm = FakeFCM(lambda c: next(answers))
    state = state_with(*many(3))
    info = client(fcm).deliver_filings(state, NOW, SITE)
    assert len(fcm.calls) == 1 and info["filings"]["retry"] == 1 and info["filings"]["errors"] == {"UNAVAILABLE": 1}
    client(fcm).deliver_filings(state, NOW + timedelta(hours=1), SITE)
    assert [m["data"]["company"] for m in fcm.messages[1:]] == [f"Company {i:02d} Limited" for i in range(3)]


def test_a_message_firebase_refuses_is_dropped_and_the_next_one_still_goes():
    answers = iter([fcm_error(400, "INVALID_ARGUMENT"), OK, OK])
    fcm = FakeFCM(lambda c: next(answers))
    state = state_with(*many(3))
    info = client(fcm).deliver_filings(state, NOW, SITE)
    pushed = [e["push"] for _, e in sorted(state["seen"].items())]
    assert pushed == ["gave_up", "sent", "sent"] and info["filings"]["gave_up"] == 1 and len(fcm.calls) == 3


def test_a_credentials_problem_stops_everything_and_tells_the_admin_once():
    fcm = FakeFCM(lambda c: fcm_error(403, "PERMISSION_DENIED"))
    tg, state = FakeTG(), state_with(*many(3))
    p = client(fcm)
    info = p.deliver_filings(state, NOW, SITE, admin=tg)
    assert len(fcm.calls) == 1 and info["down"] == {"all": "PERMISSION_DENIED"}
    assert len(tg.admin) == 1 and "Cloud Messaging API Admin" in tg.admin[0] and "PERMISSION_DENIED" in tg.admin[0]
    assert all("push" not in e for e in state["seen"].values())  # nothing was lost: they wait for the fix
    p.deliver_filings(state, NOW + timedelta(hours=1), SITE, admin=tg)
    assert len(tg.admin) == 1  # one note per cause, not one per run


def test_the_admin_hears_when_push_recovers_and_the_down_flag_clears():
    script = {"answer": fcm_error(403, "PERMISSION_DENIED")}
    fcm = FakeFCM(lambda c: script["answer"])
    tg, state = FakeTG(), state_with(*many(2))
    p = client(fcm)
    p.deliver_filings(state, NOW, SITE, admin=tg)
    script["answer"] = OK
    info = p.deliver_filings(state, NOW + timedelta(hours=1), SITE, admin=tg)
    assert "down" not in info and "down" not in state["push"] and "recovered" in tg.admin[-1]


def test_apns_key_problems_are_explained_in_plain_words():
    fcm = FakeFCM(lambda c: fcm_error(401, "UNAUTHENTICATED", "THIRD_PARTY_AUTH_ERROR"))
    tg = FakeTG()
    client(fcm).deliver_filings(state_with(entry()), NOW, SITE, admin=tg)
    assert "APNs key" in tg.admin[0]


def test_an_expired_token_is_replaced_once_and_the_send_repeated():
    answers = iter([fcm_error(401, "UNAUTHENTICATED"), OK])
    fcm, tok = FakeFCM(lambda c: next(answers)), FakeToken()
    state = state_with(entry())
    client(fcm, tok).deliver_filings(state, NOW, SITE)
    assert tok.mints == [False, True] and len(fcm.calls) == 2 and next(iter(state["seen"].values()))["push"] == "sent"


def test_a_network_error_is_a_retry_not_a_crash_and_prints_no_request_text(capsys):
    class Boom(FakeFCM):
        def post(self, *a, **k):
            raise requests.ConnectionError(f"https://fcm.googleapis.com ... Bearer {TOKEN}")
    state = state_with(entry())
    info = client(Boom()).deliver_filings(state, NOW, SITE)
    out = capsys.readouterr()
    assert info["filings"]["errors"] == {"network": 1}
    assert TOKEN not in out.out + out.err and "push" not in next(iter(state["seen"].values()))


def test_failing_to_get_a_google_token_never_raises_and_never_prints_its_message(capsys):
    class Bad:
        def get(self, force=False):
            raise RuntimeError(f"invalid_grant {SECRET}")
    tg, state = FakeTG(), state_with(entry())
    info = client(token=Bad()).deliver_filings(state, NOW, SITE, admin=tg)
    out = capsys.readouterr()
    assert info["down"] == {"all": "token_RuntimeError"}
    assert SECRET not in out.out + out.err + json.dumps(info) + json.dumps(state) + " ".join(tg.admin)


def test_a_bug_inside_push_is_contained():
    def bad_checkpoint():
        raise RuntimeError("disk full")
    info = client().deliver_filings(state_with(entry()), NOW, SITE, checkpoint=bad_checkpoint)
    assert info["error"] == "RuntimeError"
    info = client().deliver_flows(st.empty_state(), page(day("2026-11-27")), NOW, checkpoint=bad_checkpoint)
    assert info["error"] == "RuntimeError"


# ---------------------------------------------------------------- the notification itself ------------------------

def test_the_ios_payload_has_a_visible_alert_high_priority_and_a_mutable_content_flag():
    fcm = FakeFCM()
    client(fcm).deliver_filings(state_with(entry(documents=[{"label": "DRHP", "url": "https://bse.test/drhp.pdf"}])), NOW, SITE)
    call = fcm.calls[0]
    assert call["url"] == "https://fcm.googleapis.com/v1/projects/nuvont-app/messages:send"
    assert call["headers"] == {"Authorization": f"Bearer {TOKEN}"}
    m = call["json"]["message"]
    assert m["topic"] == "new_filings"
    assert m["notification"] == {"title": "New DRHP filed",
                                 "body": "Example Industries Limited · SME · Engineering · Example Capital Private Limited, "
                                         "Second Bankers Limited"}
    assert m["apns"]["headers"]["apns-priority"] == "10" and m["apns"]["headers"]["apns-push-type"] == "alert"
    aps = m["apns"]["payload"]["aps"]
    assert aps["sound"] == "default" and aps["mutable-content"] == 1 and aps["thread-id"] == "new_filings"
    assert set(m) == {"topic", "notification", "data", "apns"}  # no token, no device, no personal field


def test_the_data_map_is_all_strings_and_carries_what_the_app_needs_to_open_the_filing():
    fcm = FakeFCM()
    client(fcm).deliver_filings(state_with(entry(documents=[{"label": "DRHP", "url": "https://bse.test/drhp.pdf"}])), NOW, SITE)
    data = fcm.messages[0]["data"]
    assert all(isinstance(k, str) and isinstance(v, str) for k, v in data.items())
    assert data == {"type": "filing", "key": "example-industries-limited", "company": "Example Industries Limited",
                    "event": "drhp_filed", "date": "2026-11-27", "segment": "sme", "sector": "Engineering",
                    "managers": "Example Capital Private Limited, Second Bankers Limited",
                    "doc_url": "https://bse.test/drhp.pdf"}


def test_the_alert_key_is_the_company_id_the_json_feed_uses():
    from radar.api import filings_feed
    state = state_with(entry(), entry("Acme Industries", first_seen=NOW - timedelta(hours=2)),
                       entry("Acme-Industries", first_seen=NOW - timedelta(hours=3)))
    fcm = FakeFCM()
    client(fcm).deliver_filings(state, NOW, SITE)
    feed = {i["name"]: i["id"] for i in filings_feed(build_companies(state, with_keys=True))}
    assert {m["data"]["company"]: m["data"]["key"] for m in fcm.messages} == feed
    assert len(set(feed.values())) == 3  # names that differ only in punctuation still get distinct ids


@pytest.mark.parametrize("docs,official,source,expected", [
    ([{"url": "http://plain.test/x.pdf"}], "https://www.sebi.gov.in/p", "https://s.test/", "https://www.sebi.gov.in/p"),
    ([{"url": "javascript:alert(1)"}], "data:text/html,hi", "https://s.test/ok", "https://s.test/ok"),
    ([{"url": "https://a.test/d.pdf"}], "https://b.test", "https://c.test", "https://a.test/d.pdf"),
    ([], "", "http://insecure.test/", "")])
def test_only_https_links_go_into_an_alert(docs, official, source, expected):
    e = entry(documents=docs, official_url=official, sources={"s": source})
    assert push_mod.filing_message(e, "x")[2]["doc_url"] == expected


def test_a_very_long_company_name_cannot_break_the_apns_collapse_id_or_the_size_limit():
    long_name = "Extraordinarily Long Named Infrastructure and Allied Services Private Limited " * 6
    fcm = FakeFCM()
    client(fcm).deliver_filings(state_with(entry(long_name, info={"sector": "S" * 400, "bankers": ", ".join(["B" * 80] * 30)})),
                                NOW, SITE)
    m = fcm.messages[0]
    cid = m["apns"]["headers"]["apns-collapse-id"]
    assert len(cid.encode()) <= 64 and re.fullmatch(r"[A-Za-z0-9-]+", cid) and cid.startswith("filing-")
    assert len(m["notification"]["body"]) <= 170
    assert len(json.dumps(fcm.calls[0]["json"], ensure_ascii=False).encode()) < 4096


def test_collapse_ids_are_short_stable_and_distinct():
    a = push_mod.collapse_id("filing", "acme|drhp_filed|2026-11-27T10:00:00+05:30")
    assert a == push_mod.collapse_id("filing", "acme|drhp_filed|2026-11-27T10:00:00+05:30")
    assert a != push_mod.collapse_id("filing", "acme|approval|2026-11-27T10:00:00+05:30")
    assert push_mod.collapse_id("flows", "2026-11-27") == "flows-2026-11-27"
    assert len(push_mod.collapse_id("filings-digest", "x" * 5000)) <= 64


def test_text_in_a_name_cannot_inject_lines_or_control_characters_into_the_alert():
    e = entry("Evil\nLine\x00 Limited\r\nSecond", info={"sector": "A\tB", "bankers": "X\ny"})
    title, body, data, _ = push_mod.filing_message(e, "evil")
    for text in (title, body, *data.values()):
        assert not re.search(r"[\x00-\x1f\x7f]", text)


# ---------------------------------------------------------------- the daily FII and DII alert ---------------------

@pytest.mark.parametrize("value,expected", [
    (1234.4, "+₹1,234 Cr"), (-1234.4, "−₹1,234 Cr"), (123456.5, "+₹1,23,457 Cr"),
    (-123456.5, "−₹1,23,457 Cr"), (0.4, "₹0 Cr"), (-0.4, "₹0 Cr"), (0, "₹0 Cr"),
    (999.5, "+₹1,000 Cr"), (12345678, "+₹1,23,45,678 Cr"), (85, "+₹85 Cr")])
def test_amounts_are_in_crore_with_indian_grouping_and_an_explicit_sign(value, expected):
    assert inr_cr(value) == expected


def test_the_flow_alert_layout():
    title, body, data, cid = push_mod.flows_message(day("2026-11-27", -1234.4, 2345.6))
    assert title == "FII & DII flows, 27 Nov"
    assert body == "FII net −₹1,234 Cr · DII net +₹2,346 Cr · Combined +₹1,111 Cr"
    assert data == {"type": "flows", "date": "2026-11-27", "fii_net_cr": "-1234.40", "dii_net_cr": "2345.60",
                    "combined_net_cr": "1111.20", "provisional": "true"}
    assert cid == "flows-2026-11-27"


def test_the_first_run_only_notes_the_latest_session_and_sends_nothing():
    fcm, saves = FakeFCM(), []
    state = st.empty_state()
    info = client(fcm).deliver_flows(state, page(day("2026-11-26"), day("2026-11-27")), NOW, checkpoint=lambda: saves.append(1))
    assert not fcm.calls and state["push"]["flows"] == "2026-11-27" and info["flows"]["seeded"] and saves == [1]


def test_a_new_session_is_sent_once_to_the_flows_topic_with_its_figures():
    fcm = FakeFCM()
    state = {**st.empty_state(), "push": {"flows": "2026-11-26"}}
    info = client(fcm).deliver_flows(state, page(day("2026-11-26"), day("2026-11-27")), NOW)
    assert info["flows"] == {"sent": 1} and state["push"]["flows"] == "2026-11-27"
    m = fcm.messages[0]
    assert m["topic"] == TOPIC_FLOWS and m["apns"]["headers"]["apns-collapse-id"] == "flows-2026-11-27"
    assert m["data"]["type"] == "flows" and m["notification"]["title"] == "FII & DII flows, 27 Nov"


def test_a_later_revision_of_the_same_session_never_alerts_again():
    fcm, saves = FakeFCM(), []
    state = {**st.empty_state(), "push": {"flows": "2026-11-26"}}
    p = client(fcm)
    p.deliver_flows(state, page(day("2026-11-27", -1000, 2000)), NOW)
    revised = p.deliver_flows(state, page(day("2026-11-27", -1100, 2100)), NOW + timedelta(hours=1), checkpoint=lambda: saves.append(1))
    assert len(fcm.calls) == 1 and revised["flows"] == {"sent": 0} and not saves  # and the state was not touched


def test_missed_days_are_not_replayed_only_the_newest_session_is_announced():
    fcm = FakeFCM()
    state = {**st.empty_state(), "push": {"flows": "2026-11-24"}}
    client(fcm).deliver_flows(state, page(day("2026-11-25"), day("2026-11-26"), day("2026-11-27")), NOW)
    assert [m["data"]["date"] for m in fcm.messages] == ["2026-11-27"] and state["push"]["flows"] == "2026-11-27"


def test_a_session_that_is_days_old_is_skipped_quietly_not_announced_late():
    fcm = FakeFCM()
    state = {**st.empty_state(), "push": {"flows": "2026-11-10"}}
    info = client(fcm).deliver_flows(state, page(day("2026-11-20")), NOW)
    assert not fcm.calls and state["push"]["flows"] == "2026-11-20" and info["flows"]["skipped_old"] == 1


def test_a_session_dated_in_the_future_is_ignored():
    fcm = FakeFCM()
    state = {**st.empty_state(), "push": {"flows": "2026-11-26"}}
    client(fcm).deliver_flows(state, page(day("2026-12-30")), NOW)
    assert not fcm.calls and state["push"]["flows"] == "2026-11-26"


def test_a_failed_flow_send_leaves_the_marker_so_the_next_run_retries():
    answers = iter([fcm_error(503, "UNAVAILABLE"), OK])
    fcm, saves = FakeFCM(lambda c: next(answers)), []
    state = {**st.empty_state(), "push": {"flows": "2026-11-26"}}
    p = client(fcm)
    first = p.deliver_flows(state, page(day("2026-11-27")), NOW, checkpoint=lambda: saves.append(1))
    assert first["flows"]["retry"] == 1 and state["push"]["flows"] == "2026-11-26" and not saves
    p.deliver_flows(state, page(day("2026-11-27")), NOW + timedelta(minutes=30))
    assert state["push"]["flows"] == "2026-11-27" and len(fcm.calls) == 2


def test_a_refused_flow_message_is_dropped_and_a_credentials_problem_is_reported():
    fcm = FakeFCM(lambda c: fcm_error(400, "INVALID_ARGUMENT"))
    state = {**st.empty_state(), "push": {"flows": "2026-11-26"}}
    client(fcm).deliver_flows(state, page(day("2026-11-27")), NOW)
    assert state["push"]["flows"] == "2026-11-27"
    fcm2, tg = FakeFCM(lambda c: fcm_error(403, "PERMISSION_DENIED")), FakeTG()
    state = {**st.empty_state(), "push": {"flows": "2026-11-26"}}
    info = client(fcm2).deliver_flows(state, page(day("2026-11-27")), NOW, admin=tg)
    assert state["push"]["flows"] == "2026-11-26" and info["down"] == {"all": "PERMISSION_DENIED"} and len(tg.admin) == 1


@pytest.mark.parametrize("bad", [None, {}, {"days": []}, {"days": [{"d": "garbage"}]}, {"days": ["x"]}])
def test_a_missing_or_malformed_flows_page_is_ignored(bad):
    fcm, saves = FakeFCM(), []
    state = st.empty_state()
    client(fcm).deliver_flows(state, bad, NOW, checkpoint=lambda: saves.append(1))
    assert not fcm.calls and not saves and "push" not in state


# ---------------------------------------------------------------- the real Google token ---------------------------

def test_the_google_token_uses_only_the_messaging_scope_and_is_reused(monkeypatch):
    from google.oauth2 import service_account
    made = []

    class Creds:
        token = "ya29.real-looking"

        @classmethod
        def from_service_account_info(cls, info, scopes=None):
            made.append((info["project_id"], tuple(scopes)))
            return cls()

        def refresh(self, request):
            made.append("refresh")
    monkeypatch.setattr(service_account, "Credentials", Creds)
    src = push_mod.GoogleToken(ACCOUNT)
    assert src.get() == "ya29.real-looking" and src.get() == "ya29.real-looking"
    assert made == [("nuvont-app", ("https://www.googleapis.com/auth/firebase.messaging",)), "refresh"]
    src.get(force=True)
    assert made.count("refresh") == 2


# ---------------------------------------------------------------- nothing secret is ever written ------------------

def test_no_secret_reaches_state_diagnostics_output_or_any_payload(tmp_path, capsys):
    answers = iter([OK, fcm_error(500, "INTERNAL")] + [OK] * 20)
    fcm = FakeFCM(lambda c: next(answers))
    state = state_with(*many(7))
    tg = FakeTG()
    p = client(fcm)
    info = p.deliver_filings(state, NOW, SITE, admin=tg)
    info.update(p.deliver_flows(state, page(day("2026-11-27")), NOW, admin=tg))
    diag.record("push", info, file=str(tmp_path / "d.json"))
    out = capsys.readouterr()
    blob = "\n".join([json.dumps(state), (tmp_path / "d.json").read_text(), out.out, out.err, " ".join(tg.admin),
                      json.dumps([c["json"] for c in fcm.calls])])
    for needle in (SECRET, "private_key", TOKEN, "kid123", "1234567890", "push@nuvont-app", "BEGIN PRIVATE"):
        assert needle not in blob, needle
    assert "Authorization" not in json.dumps([c["json"] for c in fcm.calls])


def test_diagnostics_hold_counts_and_short_codes_only():
    fcm = FakeFCM(lambda c: fcm_error(503, "UNAVAILABLE"))
    info = client(fcm).deliver_filings(state_with(*many(3)), NOW, SITE)
    assert info == {"configured": True, "topics": ["new_filings", "daily_fii_dii"],
                    "filings": {"eligible": 3, "sent": 0, "retry": 1, "errors": {"UNAVAILABLE": 1}}}


# ---------------------------------------------------------------- the two jobs ------------------------------------

def _job_env(monkeypatch, tmp_path, page_days):
    paths = {"RADAR_STATE": "state.json", "RADAR_FLOWS": "flows.json", "RADAR_SITE": "site/index.html", "RADAR_API": "site/api",
             "RADAR_MARKET": "market.json", "RADAR_UNIVERSE": "universe.json", "RADAR_IPOS": "ipos.json",
             "RADAR_DIRECTORIES": "dirs.json", "RADAR_BANKERS": "bankers.json", "RADAR_BANKERS_SEED": "seed.csv",
             "RADAR_LISTINGS": "listings.json", "RADAR_FLOWS_SEED": "none.csv"}
    for k, v in paths.items():
        monkeypatch.setenv(k, str(tmp_path / v))
    monkeypatch.setenv("GITHUB_REPOSITORY", "Owner/nuvont-capital")
    (tmp_path / "flows.json").write_text(json.dumps({"days": page_days, "updated": "2026-11-27T19:00:00+05:30"}))
    st.save(tmp_path / "state.json", state_with(*many(2), since=NOW - timedelta(hours=6)))
    monkeypatch.setattr(market_job.market, "refresh", lambda *a, **k: ({}, {"ok": True, "note": ""}))
    monkeypatch.setattr(market_job.flows, "refresh", lambda *a, **k: (None, {"ok": True}))
    monkeypatch.setattr(market_job.desk, "refresh_desk", lambda *a, **k: (None, None, {}))
    monkeypatch.setattr(market_job, "Fetcher", lambda *a, **k: None)
    monkeypatch.setattr(market_job, "datetime", type("D", (), {"now": staticmethod(lambda tz=None: NOW)}))


def _with_push(monkeypatch, fcm):
    monkeypatch.setattr(market_job.Push, "from_env", classmethod(lambda cls, env=None: Push(ACCOUNT_JSON, session=fcm, token_source=FakeToken(), pause=0)))


def _count_saves(monkeypatch):
    saves = []
    real = st.save
    monkeypatch.setattr(market_job.st, "save", lambda path, state: (saves.append(str(path)), real(path, state))[1])
    return saves


def test_the_market_job_writes_state_json_only_when_the_flows_marker_moves(monkeypatch, tmp_path):
    _job_env(monkeypatch, tmp_path, [day("2026-11-26"), day("2026-11-27")])
    state_file = tmp_path / "state.json"
    marked = json.loads(state_file.read_text())
    marked["push"] = {"since": "2026-11-27T13:30:00+05:30", "flows": "2026-11-27"}
    st.save(state_file, marked)
    saves, fcm = _count_saves(monkeypatch), FakeFCM()
    _with_push(monkeypatch, fcm)
    market_job.main()  # an ordinary tick: nothing new
    assert saves == [] and not fcm.calls
    assert (tmp_path / "site" / "api" / "meta.json").exists() and (tmp_path / "site" / "index.html").exists()
    marked["push"]["flows"] = "2026-11-26"  # the evening report for the 27th arrives
    state_file.write_text(json.dumps(marked))  # written directly, so the counter sees only the job's own saves
    market_job.main()
    assert len(saves) == 1 and len(fcm.calls) == 1 and json.loads(state_file.read_text())["push"]["flows"] == "2026-11-27"
    market_job.main()  # the next tick: the same session is not announced twice and nothing is written
    assert len(saves) == 1 and len(fcm.calls) == 1


def test_the_market_job_without_the_secret_never_saves_state_and_records_that_push_is_off(monkeypatch, tmp_path):
    _job_env(monkeypatch, tmp_path, [day("2026-11-27")])
    monkeypatch.delenv("FCM_SERVICE_ACCOUNT_JSON", raising=False)
    saves = _count_saves(monkeypatch)
    market_job.main()
    assert saves == []
    assert json.loads((tmp_path / "diagnostics.json").read_text())["push"] == {"configured": False}


def test_the_market_job_keeps_the_filings_half_of_the_diagnostics(monkeypatch, tmp_path):
    _job_env(monkeypatch, tmp_path, [day("2026-11-27")])
    diag.record("push", {"configured": True, "topics": ["new_filings", "daily_fii_dii"],
                         "filings": {"eligible": 2, "sent": 2}, "down": {"all": "PERMISSION_DENIED"}})
    _with_push(monkeypatch, FakeFCM())
    market_job.main()
    d = json.loads((tmp_path / "diagnostics.json").read_text())["push"]
    assert d["filings"] == {"eligible": 2, "sent": 2} and "flows" in d and "down" not in d


def _hourly_env(monkeypatch, tmp_path, order, fcm):
    for k, v in {"RADAR_STATE": "state.json", "RADAR_FLOWS": "flows.json", "RADAR_SITE": "site/index.html",
                 "RADAR_API": "site/api", "RADAR_MARKET": "market.json", "RADAR_IPOS": "ipos.json", "RADAR_DIRECTORIES": "dirs.json",
                 "RADAR_BANKERS": "bankers.json", "RADAR_BANKERS_SEED": "seed.csv", "RADAR_LISTINGS": "listings.json",
                 "RADAR_FLOWS_SEED": "none.csv"}.items():
        monkeypatch.setenv(k, str(tmp_path / v))
    monkeypatch.setenv("GITHUB_REPOSITORY", "Owner/nuvont-capital")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    (tmp_path / "flows.json").write_text(json.dumps({"days": [day("2026-11-26"), day("2026-11-27")], "updated": "x"}))
    state = state_with(*many(2))
    state["push"]["flows"] = "2026-11-26"
    st.save(tmp_path / "state.json", state)

    class WA:
        @classmethod
        def from_env(cls):
            return cls()

        def deliver(self, *a, **k):
            order.append("whatsapp")
            return {"configured": False}
    monkeypatch.setattr(radar_run, "WhatsApp", WA)
    monkeypatch.setattr(radar_run, "run_once", lambda *a, **k: order.append("telegram") or [])
    monkeypatch.setattr(radar_run, "Fetcher", lambda *a, **k: None)
    monkeypatch.setattr(radar_run, "all_sources", lambda: [])
    monkeypatch.setattr(radar_run, "fetch_sector_heatmap", lambda f, n: {"groups": {}})
    monkeypatch.setattr(radar_run.ipowatch, "refresh", lambda *a, **k: (None, {"ok": True}))
    monkeypatch.setattr(radar_run.flows, "refresh", lambda *a, **k: (None, {"ok": True}))
    monkeypatch.setattr(radar_run.directories, "refresh", lambda *a, **k: (None, {"ok": True}))
    monkeypatch.setattr(radar_run, "refresh_market", lambda *a, **k: None)
    monkeypatch.setattr(radar_run, "repair_bankers", lambda *a, **k: 0)
    monkeypatch.setattr(radar_run.desk, "refresh_desk", lambda *a, **k: (None, None, {}))
    monkeypatch.setattr(radar_run.desk, "price_alert", lambda *a, **k: None)
    monkeypatch.setattr(radar_run, "datetime", type("D", (), {"now": staticmethod(lambda tz=None: NOW)}))
    monkeypatch.setattr(radar_run.Push, "from_env", classmethod(lambda cls, env=None: Push(
        ACCOUNT_JSON, session=fcm, token_source=FakeToken(), pause=0)))


def test_the_hourly_job_sends_push_after_telegram_and_whatsapp_and_saves_what_it_sent(monkeypatch, tmp_path):
    order = []
    fcm = FakeFCM(lambda c: order.append("push") or OK)
    _hourly_env(monkeypatch, tmp_path, order, fcm)
    radar_run.main()
    assert order == ["telegram", "whatsapp", "push", "push", "push"]
    assert [m["topic"] for m in fcm.messages] == ["new_filings", "new_filings", "daily_fii_dii"]
    saved = json.loads((tmp_path / "state.json").read_text())
    assert {e["push"] for e in saved["seen"].values()} == {"sent"} and saved["push"]["flows"] == "2026-11-27"
    d = json.loads((tmp_path / "diagnostics.json").read_text())["push"]
    assert d == {"configured": True, "topics": ["new_filings", "daily_fii_dii"], "filings": {"eligible": 2, "sent": 2}, "flows": {"sent": 1}}
    assert json.loads((tmp_path / "site" / "api" / "meta.json").read_text())["site"] == "https://owner.github.io/nuvont-capital/"
    order.clear()
    radar_run.main()  # the next hour: nothing new, nothing sent
    assert order == ["telegram", "whatsapp"]


def test_a_firebase_failure_never_stops_the_rest_of_the_hourly_job(monkeypatch, tmp_path):
    order = []
    fcm = FakeFCM(lambda c: fcm_error(403, "PERMISSION_DENIED"))
    _hourly_env(monkeypatch, tmp_path, order, fcm)
    radar_run.main()
    assert order == ["telegram", "whatsapp"] and (tmp_path / "site" / "index.html").exists()
    assert (tmp_path / "site" / "api" / "filings.json").exists()
    d = json.loads((tmp_path / "diagnostics.json").read_text())["push"]
    assert d["down"] == {"all": "PERMISSION_DENIED"} and len(fcm.calls) == 2  # one filing try, one flows try, then it waits
    saved = json.loads((tmp_path / "state.json").read_text())
    assert all("push" not in e for e in saved["seen"].values()) and saved["push"]["flows"] == "2026-11-26"
