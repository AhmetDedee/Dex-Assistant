import threading
import http.client
import json
import ssl
from types import SimpleNamespace
from unittest.mock import Mock
import pytest

import phone_panel as phone


@pytest.fixture
def remote():
    ui = SimpleNamespace(paused=False,local_only=False,on_text_command=Mock())
    return phone.Controller(ui)


def pair(remote):
    status,body = remote.handle({"pin":remote.pin},"")
    assert status==200
    return "Bearer "+body["token"]


def test_one_time_pairing(remote):
    pin = remote.pin
    auth = pair(remote)
    assert remote.handle({"pin":pin},"")[0]==401
    assert remote.handle({"action":"command","text":"test"},"Bearer fake")[0]==401
    remote.ui.on_text_command.assert_not_called()
    assert remote.handle({"action":"command","text":"test"},auth)[0]==200
    remote.ui.on_text_command.assert_called_once_with("test")
    remote.handle({"action":"disconnect"},auth)
    assert remote.handle({"action":"status"},auth)[0]==401


def test_attempts_and_expiry(remote):
    for _ in range(5):
        assert remote.handle({"pin":"x"},"")[0]==401
    assert remote.handle({"pin":remote.pin},"")[0]==401
    remote.new_pin()
    auth = pair(remote)
    remote.until = 0
    assert remote.handle({"action":"off"},auth)[0]==401


@pytest.mark.parametrize("action",["off","restart","hibernate","command"])
def test_power_only_after_confirmation(remote,action,monkeypatch):
    run = Mock()
    monkeypatch.setattr(phone.subprocess,"run",run)
    auth = pair(remote)
    cmd = {"action":action,"text":"Bilgisayarı kapat"}
    remote.handle(cmd,auth)
    assert remote.handle({"action":"confirm","confirm":"bad"},auth)[0]==409
    code = remote.handle(cmd,auth)[1]["confirm"]
    run.assert_not_called()
    request = {"action":"confirm","confirm":code}
    assert remote.handle(request,auth)[0]==200
    assert remote.handle(request,auth)[0]==409
    assert run.call_count==1
    assert "/f" not in run.call_args.args[0]


def test_youtube(remote,monkeypatch):
    play = Mock(return_value="ok")
    monkeypatch.setattr(phone,"browser_control",play)
    auth = pair(remote)
    remote.handle({"action":"command","text":"YouTube’da Tarkan aç"},auth)
    play.assert_called_once_with("play_youtube",query="Tarkan")
    opened = Mock()
    monkeypatch.setattr(phone.webbrowser,"open",opened)
    phone.youtube("https://youtu.be/abcdefghijk?x=2")
    opened.assert_called_once_with("https://www.youtube.com/watch?v=abcdefghijk&autoplay=1")
    phone.youtube("https://other.test/abcdefghijk")
    assert opened.call_count==1
    remote.ui.local_only = True
    assert remote.handle({"action":"youtube","text":"a"},auth)[0]==409
    remote.ui.paused = True
    assert remote.handle({"action":"command","text":"abc"},auth)[0]==409


def test_real_https(remote):
    with phone.PhoneServer(remote.ui,"127.0.0.1","127.0.0.0/8",0) as server:
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            def request(origin,body,auth=""):
                conn = http.client.HTTPSConnection(server.host,context=ssl._create_unverified_context(),timeout=5)
                conn.request("POST","/control",json.dumps(body),{"Origin":origin,"Authorization":auth,"Content-Type":"application/json"})
                res = conn.getresponse()
                result = res.status,json.loads(res.read())
                conn.close()
                return result
            pin = {"pin":server.controller.pin}
            origin = "https://"+server.host
            assert request("https://foreign.test",pin)[0]==403
            token = request(origin,pin)[1]["token"]
            assert request(origin,{"action":"command","text":"hello"},"Bearer "+token)[0]==200
            remote.ui.on_text_command.assert_called_once_with("hello")
        finally:
            server.shutdown()


@pytest.mark.parametrize("duration,hours",[("8 Saat",8),("24 Saat",24),("1 Hafta",168),("1 Ay",28*24),("SINIRSIZ",None)])
def test_period(duration,hours,monkeypatch):
    now = phone.dt.datetime(2027,1,31,11,12).timestamp()
    monkeypatch.setattr(phone.time,"time",lambda:now)
    ctrl = phone.Controller(SimpleNamespace(paused=False),duration)
    auth = pair(ctrl)
    if hours:
        assert ctrl.until==now+hours*3600
        now += hours*3600
        assert ctrl.handle({"action":"status"},auth)[0]==401
    else:
        now += 100000000
        assert ctrl.handle({"action":"status"},auth)[0]==200


def test_restore_and_revoke(remote,tmp_path,monkeypatch):
    pytest.importorskip("win32crypt")
    monkeypatch.setattr(phone,"STATE",tmp_path/"phone.dat")
    params = dict(ui=remote.ui,host="127.0.0.1",network="127.0.0.0/8",port=0,adapter="test",duration="SINIRSIZ")
    with phone.PhoneServer(**params) as server:
        auth = pair(server.controller)
        fingerprint = server.fingerprint
    assert auth[7:].encode() not in phone.STATE.read_bytes()
    with phone.PhoneServer(**params,state=phone.read_state()) as server:
        assert server.fingerprint==fingerprint
        assert server.controller.handle({"action":"status"},auth)[0]==200
        server.controller.handle({"action":"disconnect"},auth)
        assert not phone.STATE.exists()


def test_tailscale_uses_own_devices(remote,monkeypatch):
    info = {"BackendState":"Running","Self":{"DNSName":"dex.example.ts.net.","UserID":1,"TailscaleIPs":["100.66.0.1"]},
            "Peer":{"a":{"UserID":1,"TailscaleIPs":["100.66.0.2"]},"b":{"UserID":2,"TailscaleIPs":["100.66.0.3"]}}}
    monkeypatch.setattr(phone,"tailscale",lambda *a: json.dumps(info))
    assert phone.tailnet_info("100.66.0.1")== (None,{"100.66.0.2"})
    info["CertDomains"]=["dex.example.ts.net"]
    assert phone.tailnet_info("100.66.0.1")[0]=="dex.example.ts.net"
    with pytest.raises(ValueError):
        phone.tailnet_info("192.168.0.5")


def test_private_transport(remote,monkeypatch,tmp_path):
    monkeypatch.setattr(phone,"tailnet_info",lambda host:(None,{"127.0.0.1"}))
    monkeypatch.setattr(phone,"STATE",tmp_path/"phone.dat")
    with phone.PhoneServer(remote.ui,"127.0.0.1","127.0.0.0/8",0,"Tailscale") as server:
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            assert server.origin=="http://"+server.host
            conn = http.client.HTTPConnection(server.host,timeout=5)
            conn.request("GET","/")
            assert conn.getresponse().status==200
            conn.close()
            conn = http.client.HTTPConnection(server.host,timeout=5)
            conn.request("POST","/control",json.dumps({"pin":server.controller.pin}),
                         {"Origin":server.origin,"Content-Type":"application/json"})
            assert conn.getresponse().status==200
            conn.close()
        finally:
            server.shutdown()


def test_trusted_domain(remote,monkeypatch):
    monkeypatch.setattr(phone,"tailnet_info",lambda host:("dex.example.ts.net",set()))
    monkeypatch.setattr(phone,"trusted_context",lambda domain:ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER))
    with phone.PhoneServer(remote.ui,"127.0.0.1","127.0.0.0/8",0,"Tailscale") as server:
        assert server.origin==f"https://dex.example.ts.net:{server.server_port}"


@pytest.mark.parametrize("text,expected",[
    ("Opera’yı aç","Opera"),("Opera GX aç","Opera GX"),("Chrome’u aç","Chrome"),
    ("Hesap makinesini aç","Hesap Makinesi"),("Spotify aç","Spotify")])
def test_installed_commands(remote,monkeypatch,text,expected):
    launch=Mock(return_value="OK")
    monkeypatch.setattr(phone.desktop,"launch",launch)
    auth=pair(remote)
    assert remote.handle({"action":"command","text":text},auth)[0]==200
    launch.assert_called_once_with(expected)


def test_app_allowlist(monkeypatch):
    start=Mock()
    monkeypatch.setattr(phone.desktop.os,"startfile",start)
    monkeypatch.setattr(phone.desktop,"installed",lambda:{"Opera GX":"GX.App"})
    phone.desktop.launch("notepad.exe & cmd")
    start.assert_not_called()
    phone.desktop.launch("Opera")
    start.assert_called_once_with("shell:AppsFolder"+chr(92)+"GX.App")


def test_wake_is_not_login(remote,monkeypatch):
    auth=pair(remote)
    wake=Mock(return_value="OK")
    monkeypatch.setattr(phone.desktop,"wake",wake)
    assert remote.handle({"action":"command","text":"Bilgisayarı aç"},auth)[1]["login"]
    wake.assert_called_once()
    remote.ui.on_text_command.assert_not_called()


def test_mobile_download_requires_tailnet(remote,monkeypatch,tmp_path):
    monkeypatch.setattr(phone,"APP_DIR",tmp_path)
    (tmp_path/"Dex.apk").write_bytes(b"apk")
    monkeypatch.setattr(phone,"tailnet_info",lambda host:(None,{"127.0.0.1"}))
    for adapter in ("Tailscale","Wi-Fi"):
        with phone.PhoneServer(remote.ui,"127.0.0.1","127.0.0.0/8",0,adapter) as server:
            threading.Thread(target=server.serve_forever,daemon=True).start()
            try:
                conn=http.client.HTTPConnection(server.host) if adapter=="Tailscale" else http.client.HTTPSConnection(server.host,context=ssl._create_unverified_context())
                conn.request("GET","/Dex.apk")
                response=conn.getresponse()
                assert response.status==(200 if adapter=="Tailscale" else 404)
                if adapter=="Tailscale":
                    assert response.read()==b"apk"
                conn.close()
            finally:
                server.shutdown()


def test_app_tiles_and_game_launch(remote,monkeypatch,tmp_path):
    shortcuts={name:tmp_path/path for name,path in phone.desktop.GAME_LINKS.items()}
    apps=dict(shortcuts)
    apps.update({name:name for name in ("Excel","Not Defteri","Paint","Hesap Makinesi","Firefox","Chrome","Word")})
    monkeypatch.setattr(phone.desktop,"installed",lambda:apps)
    start=Mock()
    monkeypatch.setattr(phone.desktop.os,"startfile",start)
    auth=pair(remote)
    assert remote.handle({"action":"apps"},auth)[1]["apps"]==["Valorant","Epic Games","Word"]
    for name,path in shortcuts.items():
        assert remote.handle({"action":"app","text":name},auth)[0]==200
        start.assert_called_with(str(path))
    remote.handle({"action":"app","text":"Epic Games"},auth)
    start.assert_called_with(str(shortcuts["Epic Games Launcher"]))
    assert phone.desktop.parse("Epic Games aç")==("app","Epic Games Launcher")
    assert phone.desktop.parse("Valorant’ı aç")==("app","Valorant")
