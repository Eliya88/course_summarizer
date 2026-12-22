import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from ui.summary_page import friendly_error, resumable  # noqa: E402


def lines(*text):
    return [t + "\n" for t in text]


def test_known_failures_get_a_plain_message_and_a_fix():
    no_credit = lines("[3] [pipeline] Processing unit 'L3'",
                      "Error code: 400 - {'error': {'message': 'Your credit balance is too low to access the API'}}")
    assert friendly_error(no_credit)[1] == "billing"
    bad_key = lines("Error code: 401 - {'error': {'type': 'authentication_error', 'message': 'invalid x-api-key'}}")
    assert friendly_error(bad_key)[1] == "settings"
    busy = lines("Error code: 429 - {'error': {'type': 'rate_limit_error'}}")
    assert "few minutes" in friendly_error(busy)[0]
    open_pdf = lines("Couldn't replace C:/x/summary.pdf - is it open in a PDF reader? It was written to ...")
    assert "open in another program" in friendly_error(open_pdf)[0]
    no_range = lines("main.py: error: --lectures 9: the course has no such lecture (its lectures are L1-4)")
    assert "No lectures in the range" in friendly_error(no_range)[0]


def test_other_failures_are_left_as_they_are():
    assert friendly_error(lines("Traceback (most recent call last):", "KeyError: 'x'")) is None
    assert friendly_error([]) is None


def test_the_spending_limit_says_when_it_comes_back_and_can_resume():
    out = lines("anthropic.BadRequestError: Error code: 400 - {'type': 'error', 'error': {'type': "
                "'invalid_request_error', 'message': 'You have reached your specified API usage limits. You will "
                "regain access on 2027-01-01 at 00:00 UTC.'}}")
    message, fix = friendly_error(out)
    assert fix == "limits" and "2027-01-01" in message and "spending limit" in message
    assert resumable(out, ["--course-dir", "c", "--lectures", "1-3"])
    no_date = friendly_error(lines("You have reached your specified API usage limits."))[0]
    assert "{when}" not in no_date and "next month" in no_date


def test_resume_is_offered_unless_running_again_would_fail_the_same_way():
    args = ["--course-dir", "c"]
    assert resumable(lines("anthropic.InternalServerError: Error code: 529 - overloaded_error"), args)
    assert resumable(lines("Traceback (most recent call last):", "ConnectionError: x"), args)
    assert not resumable(lines("Already in s.pdf: L2 - Two. Choose lectures (or chapters) that aren't in it yet."), args)
    assert not resumable(lines("error: --lectures 9: the course has no such lecture (its lectures are L1-8)"), args)


def test_no_resume_after_a_run_that_skipped_whats_saved():
    # Running it again would skip what's saved again, and pay twice for what the failed run finished.
    limit = lines("You have reached your specified API usage limits. You will regain access on 2027-01-01.")
    assert not resumable(limit, ["--course-dir", "c", "--no-cache"])
    assert not resumable(limit, ["--course-dir", "c", "--rebuild", "3"])
