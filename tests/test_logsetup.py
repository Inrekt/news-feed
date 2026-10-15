import logging

from newsfeed.logsetup import RedactFilter


def test_secret_redacted_in_message_and_args():
    flt = RedactFilter(["123456:ABC-secret"])
    record = logging.LogRecord("x", logging.INFO, "f", 1, "url https://api.telegram.org/bot%s/send", ("123456:ABC-secret",), None)
    flt.filter(record)
    assert "123456:ABC-secret" not in record.getMessage()
    assert "***" in record.getMessage()


def test_empty_secrets_ignored():
    flt = RedactFilter(["", None])
    record = logging.LogRecord("x", logging.INFO, "f", 1, "hello", (), None)
    assert flt.filter(record)
    assert record.getMessage() == "hello"


def test_secret_redacted_in_traceback():
    flt = RedactFilter(["123456:ABC-secret"])
    try:
        raise RuntimeError("POST https://api.telegram.org/bot123456:ABC-secret/sendMessage failed")
    except RuntimeError:
        import sys
        record = logging.LogRecord("x", logging.ERROR, "f", 1, "boom", (), sys.exc_info())
    flt.filter(record)
    formatted = logging.Formatter().format(record)
    assert "123456:ABC-secret" not in formatted
    assert "RuntimeError" in formatted
