"""The second reader: OpenAI answers the Research Desk's questions only after both Gemini models have said their daily quota is spent, never before, never
without a key, and never more than the run's call allowance. Same JSON, same checks on the numbers; no network."""
import json

import pytest

from radar import openai_reader as oa
from radar import research_scan as sc
from radar import research_worker as rw
from radar.watchlist_net import Resp

DAY = '{"error": {"code": 429, "message": "quota", "details": [{"violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}]}}'
BILLING = '{"error": {"message": "You exceeded your current quota, please check your plan and billing details.", "type": "insufficient_quota"}}'
BODY = sc.request("You read a prospectus. Reply with JSON only.", {"company": "Test Co", "extracts": "text"}, 2000)


def chat(content, finish="stop"):
    return json.dumps({"choices": [{"message": {"content": content}, "finish_reason": finish}]})


class Net:
    """replies: {host: [(status, text), ...]}; every post is recorded."""
    def __init__(self, replies):
        self.replies = {h: list(v) for h, v in replies.items()}
        self.posts, self.refused, self.last, self.slept = [], set(), {}, []
        self.clock = lambda: 0.0

    def sleep(self, s):
        self.slept.append(s)

    def post_json(self, url, body, gap=1.0, headers=None, timeout=60):
        host = url.split("/")[2]
        self.posts.append((host, body, headers or {}))
        status, text = self.replies[host].pop(0)
        self.last = {"status": status, "error": "" if status < 400 else f"HTTP {status}", "note": text[:1500] if status >= 400 else ""}
        if status in (403, 429):
            self.refused.add(host)
        return Resp(status, text)


@pytest.fixture(autouse=True)
def reset_second_reader():
    saved = dict(sc.ALT)
    sc.ALT.update(key="", model="", left=0, on=False, used=0, why="")
    yield
    sc.ALT.update(saved)


def on(left=5):
    sc.ALT.update(key="sk-test-key-123456789012345", model="gpt-4.1-mini", left=left, on=False, used=0, why="")


def ask(net, fallback="gemini-fallback", body=BODY, **kw):
    tally, diag = {"calls": 0, "refused": False}, {}
    obj = sc.ask(net, sc.Pacer(net), "gkey", "gemini-main", body, diag, "story", tally, fallback)
    return obj, diag, tally


# ------------------------------------------------------------------------------------------------------------ the request and the answer ----
def test_a_request_becomes_a_chat_request_with_the_same_words():
    c = oa.to_chat("gpt-4.1-mini", BODY)
    assert c["messages"][0] == {"role": "system", "content": "You read a prospectus. Reply with JSON only."}
    assert json.loads(c["messages"][1]["content"]) == {"company": "Test Co", "extracts": "text"}
    assert c["response_format"] == {"type": "json_object"} and c["max_completion_tokens"] == 2000 and c["temperature"] == 0.1


def test_a_thinking_model_takes_no_temperature_and_a_bigger_token_limit_and_json_is_always_named():
    c = oa.to_chat("o4-mini", sc.request("Write the sections.", {"a": 1}, 1000))
    assert "temperature" not in c and c["max_completion_tokens"] == 3000
    assert "json" in c["messages"][0]["content"].lower()


def test_the_gpt_5_and_gpt_6_families_are_treated_as_thinking_models_and_gpt_4_is_not():
    for model in ("gpt-5-mini", "gpt-5.4-nano", "gpt-6-luna", "gpt-6.2-sol"):
        c = oa.to_chat(model, sc.request("Write the sections.", {"a": 1}, 1000))
        assert "temperature" not in c and c["max_completion_tokens"] == 3000, model
    for model in ("gpt-4.1-mini", "gpt-4o-mini"):
        c = oa.to_chat(model, sc.request("Write the sections.", {"a": 1}, 1000))
        assert c["temperature"] == 0.1 and c["max_completion_tokens"] == 1000, model


def test_a_request_that_carries_a_pdf_cannot_be_sent():
    pdf = {"contents": [{"role": "user", "parts": [{"text": "read"}, {"inline_data": {"mime_type": "application/pdf", "data": "AAAA"}}]}]}
    assert oa.to_chat("gpt-4.1-mini", pdf) is None
    assert oa.call_openai(Net({}), "k", "gpt-4.1-mini", pdf) == (None, "unsupported")


def test_the_answer_is_read_the_same_way_and_the_key_goes_only_in_the_header():
    net = Net({oa.HOST: [(200, chat('{"a": 1}'))]})
    assert oa.call_openai(net, "sk-secret", "gpt-4.1-mini", BODY) == ({"a": 1}, "ok")
    host, body, headers = net.posts[0]
    assert headers["Authorization"] == "Bearer sk-secret" and "sk-secret" not in json.dumps(body)


def test_a_cut_off_answer_is_kept_whole_and_a_filtered_one_is_never_asked_again():
    net = Net({oa.HOST: [(200, chat('{"a": [1, 2', "length")), (200, chat("", "content_filter"))]})
    assert oa.call_openai(net, "k", "gpt-4.1-mini", BODY) == ({"a": [1, 2]}, "ok") and net.last["finish"] == "MAX_TOKENS"
    assert oa.call_openai(net, "k", "gpt-4.1-mini", BODY) == (None, "unreadable") and net.last["finish"] == "SAFETY" and "SAFETY" in sc.NO_REREAD


@pytest.mark.parametrize("status,want", [(429, "refused"), (403, "refused"), (500, "failed"), (404, "failed")])
def test_other_answers_are_named_plainly(status, want):
    assert oa.call_openai(Net({oa.HOST: [(status, '{"error": {}}')]}), "k", "gpt-4.1-mini", BODY)[1] == want


def test_garbage_and_bad_model_names_are_not_trusted():
    assert oa.call_openai(Net({oa.HOST: [(200, "not json")]}), "k", "gpt-4.1-mini", BODY) == (None, "unreadable")
    assert oa.call_openai(Net({}), "k", "bad model!", BODY) == (None, "bad-model-name")


# ------------------------------------------------------------------------------------------------------------------ when it is used ----
def test_it_answers_only_after_both_gemini_models_have_spent_their_daily_quota_and_then_for_the_rest_of_the_run():
    on()
    net = Net({sc.GEMINI_HOST: [(429, DAY), (429, DAY)], oa.HOST: [(200, chat('{"blocks": {}}')), (200, chat('{"x": 2}'))]})
    obj, diag, tally = ask(net)
    assert obj == {"blocks": {}} and diag["quota_switch"] == "second reader" and sc.ALT["on"] and sc.ALT["used"] == 1 and tally["calls"] == 3 and not tally["refused"]
    assert [h for h, _, _ in net.posts] == [sc.GEMINI_HOST, sc.GEMINI_HOST, oa.HOST], "main model, then the fallback model, and only then the second reader"
    n = len(net.posts)
    obj2, _, _ = ask(net)
    assert obj2 == {"x": 2} and [h for h, _, _ in net.posts[n:]] == [oa.HOST], "later calls go straight to it: Gemini will not recover today"


def test_it_is_not_asked_while_gemini_still_answers():
    on()
    net = Net({sc.GEMINI_HOST: [(200, json.dumps({"candidates": [{"content": {"parts": [{"text": '{"ok": 1}'}]}}]}))]})
    assert ask(net)[0] == {"ok": 1} and sc.ALT["used"] == 0 and not sc.ALT["on"] and all(h == sc.GEMINI_HOST for h, _, _ in net.posts)


def test_without_a_key_nothing_changes_and_the_run_stops_as_before():
    net = Net({sc.GEMINI_HOST: [(429, DAY), (429, DAY)]})
    obj, diag, tally = ask(net)
    assert obj is None and tally["refused"] is True and not sc.ALT["on"] and sc.ALT["used"] == 0 and all(h == sc.GEMINI_HOST for h, _, _ in net.posts)


def test_the_runs_call_allowance_is_a_ceiling():
    on(left=1)
    net = Net({sc.GEMINI_HOST: [(429, DAY), (429, DAY)], oa.HOST: [(200, chat('{"a": 1}'))]})
    assert ask(net)[0] == {"a": 1} and sc.ALT["left"] == 0
    obj, _, tally = ask(net)
    assert obj is None and tally["refused"] is True and len(net.posts) == 3, "nothing more is sent once the allowance is used"


def test_an_account_with_no_credit_ends_its_use_for_the_run_without_spending_more_calls():
    on()
    net = Net({sc.GEMINI_HOST: [(429, DAY), (429, DAY)], oa.HOST: [(429, BILLING)]})
    obj, diag, tally = ask(net)
    assert obj is None and tally["refused"] is True and sc.ALT["left"] == 0 and diag["story"] == "refused"
    assert sc.ALT["why"] == "HTTP 429, the account has no credit or has reached its spending limit" and "sk-test" not in sc.ALT["why"]
    assert "second reader then stopped: HTTP 429, the account has no credit" in rw.Report().line()
    assert "sk-test" not in json.dumps(diag)


def test_a_busy_server_is_asked_again_and_a_pdf_pass_is_left_undone_without_counting():
    on()
    sc.ALT["on"] = True
    net = Net({oa.HOST: [(503, "{}"), (200, chat('{"a": 1}'))]})
    obj, _, tally = ask(net)
    assert obj == {"a": 1} and sc.ALT["used"] == 2 and 15 in net.slept
    pdf = {"contents": [{"role": "user", "parts": [{"inline_data": {"mime_type": "application/pdf", "data": "AAAA"}}]}]}
    obj, diag, tally = ask(Net({}), body=pdf)
    assert obj is None and sc.ALT["used"] == 2 and tally["calls"] == 0 and diag["story"] == "unsupported"


# --------------------------------------------------------------------------------------------------------------------- the worker's side ----
@pytest.mark.parametrize("env,key,model,left", [
    ({}, "", "", 0),
    ({"OPENAI_API_KEY": "  sk-abc123456789012345  "}, "sk-abc123456789012345", "gpt-4.1-mini", 150),
    ({"OPENAI_API_KEY": "sk-abc123456789012345", "OPENAI_MODEL": "gpt-5-mini", "RESEARCH_OPENAI_MAX_CALLS": "40"}, "sk-abc123456789012345", "gpt-5-mini", 40),
    ({"OPENAI_API_KEY": "sk-abc123456789012345", "RESEARCH_OPENAI_MAX_CALLS": "99999"}, "sk-abc123456789012345", "gpt-4.1-mini", 600),
    ({"OPENAI_API_KEY": "sk-abc123456789012345", "RESEARCH_OPENAI_MAX_CALLS": "lots"}, "sk-abc123456789012345", "gpt-4.1-mini", 150),
    ({"OPENAI_API_KEY": "sk-abc123456789012345", "OPENAI_MODEL": "bad model!"}, "", "", 0),
])
def test_the_second_reader_is_set_up_from_the_environment_and_off_without_a_key(env, key, model, left):
    rw.configure_second_reader(env)
    assert (sc.ALT["key"], sc.ALT["model"], sc.ALT["left"], sc.ALT["on"]) == (key, model, left, False)


def test_a_run_whose_gemini_quota_is_spent_goes_ahead_only_when_the_second_reader_is_ready(monkeypatch):
    monkeypatch.setattr(rw, "quota_available", lambda *a, **k: False)
    assert rw.reader_available(None, "k", ["m"]) is False and not sc.ALT["on"]
    on()
    assert rw.reader_available(None, "k", ["m"]) is True and sc.ALT["on"] is True
    monkeypatch.setattr(rw, "quota_available", lambda *a, **k: True)
    sc.ALT["on"] = False
    assert rw.reader_available(None, "k", ["m"]) is True and sc.ALT["on"] is False, "Gemini first, always"


def test_the_report_says_how_much_the_second_reader_did():
    on()
    sc.ALT["used"] = 7
    assert "second reader (gpt-4.1-mini) made 7 of the model calls" in rw.Report().line()
