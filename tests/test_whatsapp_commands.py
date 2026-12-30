"""Exercise current WhatsApp routes without opening a chat or sending a message."""
from unittest.mock import Mock
import pytest
import actions.whatsapp as whatsapp
from actions.local_assistant import local_action


@pytest.fixture
def routes(monkeypatch):
    calls = {}
    for name in ("_open_whatsapp_web", "_open_whatsapp_desktop_via_scheme",
                 "_search_whatsapp_desktop_contact", "_auto_send_with_pyautogui"):
        calls[name] = Mock(return_value=(True,"mock"))
        monkeypatch.setattr(whatsapp, name, calls[name], raising=False)
    monkeypatch.setattr(whatsapp, "_contact_candidates", lambda: [
        {"display_name":"Annem","value":"905551112233"}])
    monkeypatch.setattr(whatsapp,"_internet_available",lambda:True)
    return calls


@pytest.mark.parametrize("text", [".","Tamam!", "Nasılsın?"])
def test_saved_contact_and_punctuation(routes, text):
    whatsapp.send_whatsapp_message(message=text, recipient_name="Anneme", send_now=False)
    routes["_open_whatsapp_desktop_via_scheme"].assert_called_once_with(
        "905551112233",text,fill_text=True)
    routes["_auto_send_with_pyautogui"].assert_not_called()


def test_missing_message_never_sends(routes):
    whatsapp.send_whatsapp_message(recipient_name="Annem", send_now=True)
    routes["_auto_send_with_pyautogui"].assert_not_called()


def test_offline_whatsapp_does_not_send(routes):
    assert "internet" in local_action("WhatsApp'tan kendime mesaj gönder")
    for call in routes.values():
        call.assert_not_called()


def test_unknown_recipient_is_not_auto_messaged(routes):
    whatsapp.send_whatsapp_message(message=".", recipient_name="kendime", send_now=True)
    search = routes["_search_whatsapp_desktop_contact"]
    assert not search.called or not search.call_args.args[2], "Unknown contact may trigger auto-send"
    routes["_auto_send_with_pyautogui"].assert_not_called()


def test_no_send_when_offline(routes,monkeypatch):
    monkeypatch.setattr(whatsapp, "_internet_available", lambda:False, raising=False)
    whatsapp.send_whatsapp_message(message=".", recipient_name="Annem", send_now=True)
    routes["_open_whatsapp_desktop_via_scheme"].assert_not_called()
    routes["_auto_send_with_pyautogui"].assert_not_called()

@pytest.mark.parametrize("target",["web","desktop"])
def test_force_send_request_is_draft_only(routes,target):
    result=whatsapp.send_whatsapp_message(message="test",recipient_name="Annem",send_now=True,app_target=target)
    assert "taslağı" in result
    routes["_auto_send_with_pyautogui"].assert_not_called()
    route="_open_whatsapp_web" if target=="web" else "_open_whatsapp_desktop_via_scheme"
    routes[route].assert_called_once_with("905551112233","test",fill_text=True)
