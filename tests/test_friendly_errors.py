import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from ui.summary_page import friendly_error  # noqa: E402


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
