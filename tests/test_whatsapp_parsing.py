from typing import Any

from app.whatsapp.parser import SIMULATOR_ENTRY_ID, build_text_payload, parse_webhook
from app.whatsapp.signature import sign, verify_signature


def test_signature_roundtrip_and_rejections() -> None:
    body = "سلام".encode()
    header = sign(body, "s3cret")
    assert verify_signature(body, header, "s3cret")
    assert not verify_signature(body + b"x", header, "s3cret")
    assert not verify_signature(body, header, "other")
    assert not verify_signature(body, None, "s3cret")
    assert not verify_signature(body, header.removeprefix("sha256="), "s3cret")


def test_parse_text_message_keeps_arabic_as_is() -> None:
    text = "السَّلامُ عليكم، بكم الكشف؟"
    payload = build_text_payload(
        wa_message_id="wamid.1",
        from_wa_id="2010",
        text=text,
        phone_number_id="99",
        profile_name="أحمد",
        timestamp=1700000000,
        entry_id="WABA",
    )
    [msg] = parse_webhook(payload)
    assert msg.text == text  # diacritics untouched
    assert msg.profile_name == "أحمد"
    assert (msg.wa_message_id, msg.from_wa_id, msg.phone_number_id) == ("wamid.1", "2010", "99")
    assert msg.timestamp == 1700000000
    assert msg.simulated is False


def test_parse_marks_simulator_payloads() -> None:
    payload = build_text_payload(
        wa_message_id="w",
        from_wa_id="1",
        text="hi",
        phone_number_id="9",
        entry_id=SIMULATOR_ENTRY_ID,
    )
    assert parse_webhook(payload)[0].simulated is True


def _payload_with(message: dict[str, Any]) -> dict[str, Any]:
    payload = build_text_payload(wa_message_id="w", from_wa_id="1", text="x", phone_number_id="9")
    payload["entry"][0]["changes"][0]["value"]["messages"] = [message]
    return payload


def test_parse_interactive_and_media() -> None:
    reply = {
        "from": "1",
        "id": "a",
        "type": "interactive",
        "interactive": {"type": "button_reply", "button_reply": {"id": "b", "title": "نعم"}},
    }
    assert parse_webhook(_payload_with(reply))[0].text == "نعم"
    image = {"from": "1", "id": "b", "type": "image", "image": {"id": "media"}}
    [msg] = parse_webhook(_payload_with(image))
    assert msg.msg_type == "image" and msg.text is None


def test_parse_ignores_statuses_and_other_objects() -> None:
    statuses = {
        "object": "whatsapp_business_account",
        "entry": [{"id": "1", "changes": [{"value": {"statuses": [{"id": "x"}]}}]}],
    }
    assert parse_webhook(statuses) == []
    assert parse_webhook({"object": "page", "entry": []}) == []
