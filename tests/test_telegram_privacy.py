from unittest.mock import patch

import pytest

from notifier import require_private_chat


@pytest.mark.parametrize(("type_", "actual"), [("group", 123), ("private", 345)])
def test_wrong_telegram_destination_is_rejected(type_, actual):
    with patch("notifier.requests.post") as post:
        post.return_value.json.return_value = {"ok": True, "result": {"id": actual, "type": type_}}
        with pytest.raises(ValueError):
            require_private_chat("not-live", "123")
        assert post.call_args.args[0].endswith("/getChat")


def test_private_telegram_check_does_not_send_message():
    with patch("notifier.requests.post") as post:
        post.return_value.json.return_value = {"ok": True, "result": {"id": 123, "type": "private"}}
        require_private_chat("not-live", "123")
        assert post.call_count == 1
        assert post.call_args.args[0].endswith("/getChat")
