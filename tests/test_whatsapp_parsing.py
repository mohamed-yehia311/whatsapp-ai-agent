from typing import Any

import pytest

from app.whatsapp.parser import (
    build_text_event,
    display_id,
    normalize_sender,
    parse_webhook,
    to_chat_id,
)
from app.whatsapp.signature import sign, verify_signature


def test_signature_roundtrip_and_rejections() -> None:
    body = "سلام".encode()
    header = sign(body, "s3cret")
    assert len(header) == 128  # hex SHA-512
    assert verify_signature(body, header, "s3cret")
    assert not verify_signature(body + b"x", header, "s3cret")
    assert not verify_signature(body, header, "other")
    assert not verify_signature(body, None, "s3cret")
    assert not verify_signature(body, "é", "s3cret")


def _event(**payload: Any) -> dict[str, Any]:
    event = build_text_event(wa_message_id="w", from_wa_id="2010", text="x")
    event["payload"].update(payload)
    return event


def test_parse_text_message_keeps_arabic_as_is() -> None:
    text = "السَّلامُ عليكم، بكم الكشف؟"
    msg = parse_webhook(
        build_text_event(
            wa_message_id="false_2010@c.us_AA",
            from_wa_id="2010",
            text=text,
            session="default",
            profile_name="أحمد",
            timestamp=1700000000,
        )
    )
    assert msg is not None
    assert msg.text == text  # diacritics untouched
    assert msg.profile_name == "أحمد"
    assert (msg.wa_message_id, msg.from_wa_id, msg.session) == (
        "false_2010@c.us_AA",
        "2010",
        "default",
    )
    assert msg.timestamp == 1700000000
    assert msg.simulated is False


def test_parse_marks_load_test_messages() -> None:
    msg = parse_webhook(
        build_text_event(wa_message_id="w", from_wa_id="1", text="hi", simulated=True)
    )
    assert msg is not None and msg.simulated is True


@pytest.mark.parametrize(
    ("chat_id", "wa_id", "reply_to"),
    [
        ("201000000001@c.us", "201000000001", "201000000001@c.us"),
        ("201000000001:12@s.whatsapp.net", "201000000001", "201000000001@c.us"),
        ("123456789012345@lid", "123456789012345@lid", "123456789012345@lid"),
    ],
)
def test_replies_go_back_to_the_sender(chat_id: str, wa_id: str, reply_to: str) -> None:
    assert normalize_sender(chat_id) == wa_id
    assert to_chat_id(wa_id) == reply_to


def test_ids_for_people() -> None:
    assert to_chat_id("+20 100-000 0001") == "201000000001@c.us"
    assert display_id("2010") == "+2010"
    assert display_id("123@lid") == "hidden number"


@pytest.mark.parametrize(
    ("payload", "msg_type"),
    [
        ({"hasMedia": True, "body": "بكم ده؟"}, "media"),
        ({"body": "", "location": {"latitude": "30"}}, "location"),
        ({"body": "", "vCards": ["BEGIN:VCARD"]}, "contact"),
    ],
)
def test_unreadable_content_has_no_text(payload: dict[str, Any], msg_type: str) -> None:
    msg = parse_webhook(_event(**payload))
    assert msg is not None
    assert msg.msg_type == msg_type and msg.text is None


@pytest.mark.parametrize(
    "event",
    [
        _event(fromMe=True),
        _event(**{"from": "1203630@g.us"}),
        _event(**{"from": "status@broadcast"}),
        _event(**{"from": "1203630@newsletter"}),
        _event(body=""),
        _event(id=None),
        {**_event(), "event": "message.reaction"},
        {"event": "message"},
        {},
    ],
)
def test_parse_ignores_everything_but_customer_messages(event: dict[str, Any]) -> None:
    assert parse_webhook(event) is None
