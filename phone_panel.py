"""Opt-in, single-phone controller. Windows-protected pairing state."""
import datetime as dt
import calendar
import hashlib
import ipaddress
import json
import os
import re
import secrets
import socket
import ssl
import subprocess
import tempfile
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

import psutil
import phone_desktop as desktop
from actions.browser import browser_control
from actions.location import norm
from app_paths import APP_DIR

POWER = {"off":"/s", "restart":"/r", "hibernate":"/h"}
MEDIA = {"play":0xB3, "next":0xB0, "prev":0xB1, "mute":0xAD, "up":0xAF, "down":0xAE}


DURATIONS = ("8 Saat","24 Saat","1 Hafta","1 Ay","SINIRSIZ")
STATE = APP_DIR / "config" / "phone.dat"


def expires(duration,now):
    if duration=="SINIRSIZ":
        return None
    if duration=="1 Ay":
        d = dt.datetime.fromtimestamp(now)
        year,month = d.year + (d.month==12),d.month%12+1
        return d.replace(year=year,month=month,day=min(d.day,calendar.monthrange(year,month)[1])).timestamp()
    return now+{"8 Saat":8,"24 Saat":24,"1 Hafta":168}[duration]*3600


def save_state(data):
    import win32crypt
    STATE.parent.mkdir(exist_ok=True)
    blob = win32crypt.CryptProtectData(json.dumps(data).encode(),"Dex",None,None,None,1)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_bytes(blob)
    tmp.replace(STATE)


def read_state():
    if not STATE.exists():
        return None
    import win32crypt
    data = json.loads(win32crypt.CryptUnprotectData(STATE.read_bytes(),None,None,None,1)[1])
    if data["until"] is not None and time.time()>=data["until"]:
        STATE.unlink(missing_ok=True)
        return None
    return data


def networks():
    stats = psutil.net_if_stats()
    result = {}
    for name, entries in psutil.net_if_addrs().items():
        if name not in stats or not stats[name].isup:
            continue
        for item in entries:
            if item.family != socket.AF_INET:
                continue
            ip = ipaddress.ip_address(item.address)
            if "tailscale" in name.lower() and ip in ipaddress.ip_network("100.64.0.0/10"):
                result["Tailscale"] = (item.address,"100.64.0.0/10")
            elif item.netmask and any(ip in ipaddress.ip_network(n)
                    for n in ("192.168.0.0/16","172.16.0.0/12","10.0.0.0/8")):
                result[name] = (item.address,str(ipaddress.ip_interface(f"{ip}/{item.netmask}").network))
    return result


def ethernet_mac():
    return next((a.address for name,items in psutil.net_if_addrs().items()
                 if name.lower()=="ethernet" for a in items if a.family==psutil.AF_LINK), "")


def tailscale(*args,timeout=8):
    exe = Path(os.environ["ProgramFiles"]) / "Tailscale" / "tailscale.exe"
    return subprocess.run([str(exe),*args],capture_output=True,check=True,
                          timeout=timeout,creationflags=subprocess.CREATE_NO_WINDOW).stdout


def tailnet_info(host):
    info = json.loads(tailscale("status","--json"))
    me = info["Self"]
    if info["BackendState"]!="Running" or host not in me["TailscaleIPs"]:
        raise ValueError("Tailscale bağlantısı yok")
    dns = me["DNSName"].rstrip(".")
    peers = {ip for peer in (info.get("Peer") or {}).values()
             if peer.get("UserID")==me["UserID"] for ip in peer["TailscaleIPs"]}
    return dns if dns in (info.get("CertDomains") or []) else None,peers


def trusted_context(domain):
    # Tailscale keeps the certificate in its own store. Never log key material.
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    with tempfile.TemporaryDirectory(dir=APP_DIR) as folder:
        cert = Path(folder)/"server.crt"
        key = Path(folder)/"server.key"
        tailscale("cert","--cert-file",str(cert),"--key-file",str(key),
                  "--min-validity=168h",domain,timeout=100)
        ctx.load_cert_chain(str(cert),str(key))
    return ctx


def tls_context(host,pem_data=None):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    if pem_data:
        cert = x509.load_pem_x509_certificate(pem_data)
    if not pem_data or cert.not_valid_after_utc <= dt.datetime.now(dt.timezone.utc):
        key = ec.generate_private_key(ec.SECP256R1())
        subject = x509.Name([x509.NameAttribute(x509.oid.NameOID.COMMON_NAME,"Dex Telefon")])
        now = dt.datetime.now(dt.timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
                .public_key(key.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now-dt.timedelta(minutes=5)).not_valid_after(now+dt.timedelta(days=366))
                .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(host))]),False)
                .sign(key,hashes.SHA256()))
        pem_data = cert.public_bytes(serialization.Encoding.PEM)+key.private_bytes(
            serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption())
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    with tempfile.TemporaryDirectory(dir=APP_DIR) as folder:
        pem = Path(folder)/"cert.pem"
        pem.write_bytes(pem_data)
        ctx.load_cert_chain(str(pem))
    return ctx, cert.fingerprint(hashes.SHA256()).hex(":").upper(), pem_data


def youtube(query):
    parts = urlparse(query.strip())
    if parts.scheme:
        video = ""
        if parts.hostname in ("youtube.com","www.youtube.com","m.youtube.com","music.youtube.com"):
            if parts.path=="/watch":
                video = parse_qs(parts.query).get("v",[""])[0]
            elif parts.path.startswith(("/shorts/","/live/")):
                video = parts.path.split("/")[2]
        elif parts.hostname=="youtu.be":
            video = parts.path.strip("/")
        if not re.fullmatch("[a-zA-Z0-9_-]{11}",video):
            return "Geçerli bir YouTube video bağlantısı gir."
        opened = webbrowser.open("https://www.youtube.com/watch?v="+video+"&autoplay=1")
        return "Video tarayıcıya gönderildi." if opened else "Tarayıcı açılamadı."
    return browser_control("play_youtube",query=query)


class Controller:
    def __init__(self,ui,duration="8 Saat",state=None,persist=None):
        self.ui = ui
        self.lock = threading.Lock()
        self.dead = False
        self.paired = False
        self.token = ""
        self.challenge = None
        self.duration = duration
        self.persist = persist
        self.new_pin()
        if state:
            self.paired = True
            self.pin = ""
            self.until = state["until"]
            self.token = state["hash"]

    def revoke(self):
        self.dead = True
        if self.persist:
            self.persist(None)

    def expired(self):
        return self.until is not None and time.time()>=self.until

    def summary(self):
        if self.until is None:
            return "Sınırsız"
        return dt.datetime.fromtimestamp(self.until).strftime("%d.%m.%Y %H:%M")

    def new_pin(self):
        self.pin = f"{secrets.randbelow(10**8):08d}"
        self.until = time.time()+180
        self.tries = 5

    def handle(self,body,authorization):
        with self.lock:
            now = time.monotonic()
            if self.dead or self.expired():
                return 401,{"message":"Süre doldu. Bilgisayarda F8 ile yeniden bağlan."}
            if not self.paired:
                pin = body.get("pin")
                if not isinstance(pin,str) or not pin.isascii() or not self.tries:
                    return 401,{"message":"Eşleştirme gerekli."}
                self.tries -= 1
                if not secrets.compare_digest(self.pin,pin):
                    return 401,{"message":f"Kod hatalı. Kalan deneme {self.tries}"}
                token = secrets.token_urlsafe(32)
                digest = hashlib.sha256(token.encode()).hexdigest()
                until = expires(self.duration,time.time())
                if self.persist:
                    self.persist({"until":until,"hash":digest,"duration":self.duration})
                self.token,self.until = digest,until
                self.pin = ""
                self.paired = True
                return 200,{"token":token,"message":"Bilgisayara bağlandın.","mac":ethernet_mac(),"expiry":self.summary(),"desktop":desktop.desktop_info()}
            digest = hashlib.sha256(authorization.removeprefix("Bearer ").encode()).hexdigest()
            if not authorization.startswith("Bearer ") or not secrets.compare_digest(digest,self.token):
                return 401,{"message":"Oturum geçersiz."}
            action = body.get("action")
            text = body.get("text","")
            if not isinstance(action,str) or not isinstance(text,str) or len(text)>600:
                return 400,{"message":"Komut geçersiz."}
            text = text.strip()
            if action=="disconnect":
                self.revoke()
                return 200,{"message":"Bağlantı kapatıldı."}
            if action=="status":
                return 200,{"message":"Dex duraklatıldı." if self.ui.paused else "Dex bağlı.","mac":ethernet_mac(),"expiry":self.summary(),"desktop":desktop.desktop_info()}
            if self.ui.paused:
                return 409,{"message":"Dex duraklatıldı."}
            if action=="apps":
                return 200,{"apps":desktop.visible_apps()}
            if action=="command":
                parsed = desktop.parse(text)
                if parsed:
                    action,text = parsed
            if action=="app":
                return 200,{"message":desktop.launch(text)}
            if action=="wake":
                return 200,{"message":desktop.wake(),"desktop":desktop.desktop_info(),"login":True}
            if action=="lock":
                return 200,{"message":desktop.lock()}
            if action=="command":
                action = {"bilgisayari kapat":"off","pc kapat":"off","yeniden baslat":"restart",
                          "bilgisayari yeniden baslat":"restart","hazirda beklet":"hibernate"}.get(norm(text).strip(".!"),action)
                match = re.fullmatch(r"youtube(?:['’]?d[ae])?\s+(.+?)\s+(?:aç|oynat)",text,re.I)
                if match:
                    action,text = "youtube",match[1]
            previous,self.challenge = self.challenge,None
            if action in POWER:
                nonce = secrets.token_urlsafe(18)
                self.challenge = (action,nonce,now+30)
                return 200,{"confirm":nonce,"message":{"off":"Bilgisayar kapatılsın mı?",
                    "restart":"Bilgisayar yeniden başlatılsın mı?","hibernate":"Hazırda bekletilsin mi?"}[action]}
            if action=="confirm":
                if not previous or now>=previous[2] or previous[1]!=body.get("confirm"):
                    return 409,{"message":"Onay süresi doldu."}
                mode = POWER[previous[0]]
                args = [os.path.join(os.environ["SystemRoot"],"System32","shutdown.exe"),mode]
                if mode!="/h":
                    args.extend(["/t","0"])
                subprocess.run(args,check=True,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
                return 200,{"message":"Güç komutu Windows’a iletildi."}
            if action in MEDIA:
                import ctypes
                key = MEDIA[action]
                for flags in (0,2):
                    ctypes.windll.user32.keybd_event(key,0,flags,0)
                return 200,{"message":"Medya komutu gönderildi."}
            if action=="youtube" and text:
                if self.ui.local_only:
                    return 409,{"message":"YouTube için Dex’te otomatik modu aç."}
                return 200,{"message":youtube(text)}
            if action=="command" and text and self.ui.on_text_command:
                self.ui.on_text_command(text)
                return 200,{"message":"Komut Dex’e iletildi. Yanıt bilgisayarda."}
            return 400,{"message":"Komutu kontrol et."}


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def reply(self,status,payload):
        page = isinstance(payload,bytes)
        data = payload if page else json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type","text/html; charset=utf-8" if page else "application/json")
        self.send_header("Cache-Control","no-store")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("Content-Security-Policy","default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        self.send_header("Content-Length",str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if (self.path=="/Dex.apk" and self.headers.get("Host")==self.server.host
                and self.server.peers is not None):
            apk = APP_DIR / "Dex.apk"
            if not apk.is_file():
                return self.reply(404,{})
            import shutil
            with apk.open("rb") as src:
                self.send_response(200)
                self.send_header("Content-Type","application/vnd.android.package-archive")
                self.send_header("Content-Disposition",'attachment; filename="Dex.apk"')
                self.send_header("Content-Length",str(apk.stat().st_size))
                self.send_header("Cache-Control","no-store")
                self.end_headers()
                shutil.copyfileobj(src,self.wfile)
            return
        if self.path=="/" and self.headers.get("Host")==self.server.host:
            self.server.reached = True
            self.reply(200,PAGE.encode())
        else:
            self.reply(404,{})

    def do_POST(self):
        try:
            n = int(self.headers.get("Content-Length","0"))
            if not 0<n<=4096:
                raise ValueError
            raw = self.rfile.read(n)
            if (self.path!="/control" or self.headers.get("Host")!=self.server.host or
                    self.headers.get("Origin")!=self.server.origin or
                    self.headers.get_content_type()!="application/json"):
                return self.reply(403,{})
            body = json.loads(raw)
            if not isinstance(body,dict):
                raise ValueError
        except (ValueError,RecursionError):
            return self.reply(400,{})
        try:
            result = self.server.controller.handle(body,self.headers.get("Authorization",""))
        except Exception:
            result = 500,{"message":"İşlem gerçekleştirilemedi."}
        self.reply(*result)


class PhoneServer(ThreadingHTTPServer):
    allow_reuse_address = False

    def __init__(self,ui,host,network,port=8765,adapter=None,duration="8 Saat",state=None):
        self.net = ipaddress.ip_network(network)
        self.reached = False
        self.peers = None
        self.domain = None
        self.fingerprint = ""
        pem = b""
        if adapter=="Tailscale":
            self.domain,self.peers = tailnet_info(host)
            self.peers_updated = time.monotonic()
            if state and state.get("domain")!=self.domain:
                raise ValueError("Adres değişti. F8 üzerinden yeniden eşleştir.")
            self.context = trusted_context(self.domain) if self.domain else None
        else:
            self.context,self.fingerprint,pem = tls_context(host,state["pem"].encode() if state else None)
        def persist(data):
            if data is None:
                STATE.unlink(missing_ok=True)
            else:
                save_state(dict(data,adapter=adapter,host=host,pem=pem.decode(),domain=self.domain))
        self.controller = Controller(ui,duration,state,persist if adapter else None)
        super().__init__((host,port),Handler)
        self.host = f"{self.domain or host}:{self.server_port}"
        self.origin = ("https://" if self.context else "http://")+self.host
        self.closed = threading.Event()
        if self.domain:
            threading.Thread(target=self.renew,daemon=True).start()

    def server_close(self):
        if hasattr(self,"closed"):
            self.closed.set()
        super().server_close()

    def renew(self):
        while not self.closed.wait(12*3600):
            try:
                self.context = trusted_context(self.domain)
            except (OSError,subprocess.SubprocessError):
                continue

    def verify_request(self,request,address):
        return ipaddress.ip_address(address[0]) in self.net

    def process_request_thread(self,request,address):
        request.settimeout(6)
        try:
            if self.peers is not None:
                if time.monotonic()-self.peers_updated>15 or address[0] not in self.peers:
                    _,self.peers = tailnet_info(self.server_address[0])
                    self.peers_updated = time.monotonic()
                if address[0] not in self.peers:
                    request.close()
                    return
            with (self.context.wrap_socket(request,server_side=True) if self.context else request) as conn:
                self.finish_request(conn,address)
        except (OSError,ValueError,subprocess.SubprocessError):
            request.close()


def restore_phone(ui):
    if not getattr(ui,"phone_window",None) and STATE.exists():
        show_phone(ui,True)


def show_phone(ui,background=False):
    import tkinter as tk
    import qrcode
    from PIL import ImageTk
    if getattr(ui,"phone_window",None):
        ui.phone_window.deiconify()
        ui.phone_window.lift()
        return
    w = tk.Toplevel(ui.root)
    ui.phone_window = w
    w.title("Dex · Telefon")
    w.configure(bg="#07191e")
    w.attributes("-topmost",True)
    w.resizable(False,False)
    server = None

    def label(text,size=10,color="#bed7db"):
        obj = tk.Label(w,text=text,fg=color,bg="#07191e",font=("Segoe UI",size),
                       wraplength=430,justify="center")
        obj.pack(padx=16,pady=4)
        return obj

    if background:
        w.withdraw()
    try:
        state = read_state()
    except Exception:
        state = None
        w.deiconify()
        label("Kayıt okunamadı. Tekrar eşleştir.",color="#ffba88")
    if background and not state:
        ui.phone_window = None
        w.destroy()
        return

    def stop():
        nonlocal server
        if server:
            ctrl = server.controller
            if ctrl.paired:
                ctrl.revoke()
            else:
                with ctrl.lock:
                    ctrl.revoke()
            server.shutdown()
            server.server_close()
            server = None
        elif state:
            STATE.unlink(missing_ok=True)
        ui.phone_window = None
        w.destroy()

    opening = False
    def start():
        nonlocal opening
        if opening:
            return
        adapter = selected.get()
        addr = networks().get(adapter)
        if not addr or (state and addr[0]!=state["host"]):
            status.configure(text="Ağ bekleniyor · "+adapter+"\nTailscale için iki cihazda aynı hesapla bağlan." if adapter=="Tailscale"
                             else "Kayıtlı ağ adresi yok. Ağ değiştiyse bağlantıyı kesip yeniden eşleştir.")
            if state:
                w.after(5000,start)
            return
        opening = True
        status.configure(text="Bağlantı hazırlanıyor…")
        period = duration.get()
        result = []
        cancelled = threading.Event()
        w.bind("<Destroy>",lambda e: cancelled.set() if e.widget==w else None)
        def build():
            try:
                obj = PhoneServer(ui,*addr,adapter=adapter,duration=period,state=state)
                result.append(obj)
                if cancelled.is_set():
                    obj.server_close()
            except Exception:
                result.append(None)
        threading.Thread(target=build,daemon=True).start()
        def ready():
            nonlocal opening
            if not result:
                w.after(150,ready)
                return
            opening = False
            if result[0] is None:
                status.configure(text="Ağ veya sertifika hazır değil. Tailscale bağlantısını kontrol et ve tekrar dene.")
                if state:
                    w.after(30000,start)
                return
            display(result[0],adapter)
        ready()

    def display(obj,adapter):
        nonlocal server
        server = obj
        threading.Thread(target=server.serve_forever,args=(.1,),daemon=True).start()
        setup.destroy()
        if state:
            ui.write_log("SYS: Telefon erişimi etkin · F8 ile yönet.")
        url = server.origin+"/"
        qr = qrcode.QRCode(box_size=5,border=4)
        qr.add_data(url)
        image = ImageTk.PhotoImage(qr.make_image().get_image(),master=w)
        pic = tk.Label(w,image=image)
        pic.image = image
        pic.pack()
        link = label(url)
        if adapter=="Tailscale" and (APP_DIR/"Dex.apk").is_file():
            def switch_qr():
                install = link.cget("text")==url
                target = url+"Dex.apk" if install else url
                code_image = qrcode.QRCode(box_size=5,border=4)
                code_image.add_data(target)
                pic.image = ImageTk.PhotoImage(code_image.make_image().get_image(),master=w)
                pic.configure(image=pic.image)
                link.configure(text=target)
                switch.configure(text="Tarayıcı QR koduna dön" if install else "Android uygulamasını indir · QR")
            switch = tk.Button(w,text="Android uygulamasını indir · QR",command=switch_qr,
                               bg="#54f5ce",fg="#07191e")
            switch.pack(pady=3)
        if server.fingerprint:
            label("Yerel sertifikanın SHA-256 izini telefonda doğrula. Eşleşmiyorsa kodu girme.",9)
            label(server.fingerprint,8)
        elif server.domain:
            label("Tailscale · Doğrulanmış HTTPS",10)
        else:
            label("Yalnızca Tailscale · HTTP trafiği özel ağ tünelinde şifrelenir.",9)
        code = label("",15,"#54f5ce")
        tk.Button(w,text="Paneli gizle  ·  F8 ile dön",command=w.withdraw).pack(pady=5)
        def tick():
            if server is None:
                return
            ctrl = server.controller
            if ctrl.dead or (ctrl.paired and ctrl.expired()) or (not ctrl.paired and not ctrl.tries):
                stop()
                return
            if ctrl.paired:
                status.configure(text=adapter+"  ·  Eşleştirildi")
                code.configure(text="Erişim · "+ctrl.summary())
            else:
                if ctrl.expired():
                    with ctrl.lock:
                        if not ctrl.paired:
                            ctrl.new_pin()
                status.configure(text=adapter+"  ·  "+("Sayfa açıldı" if server.reached else "Telefondan bağlantı bekleniyor"))
                code.configure(text=f"Kod   {ctrl.pin}   ·   {int(ctrl.until-time.time())} sn")
            w.after(500,tick)
        tick()

    from tkinter import ttk
    w.protocol("WM_DELETE_WINDOW",lambda: w.withdraw() if state or (server and server.controller.paired) else stop())
    label("D.E.X    /    TELEFON",15,"#54f5ce")
    status = label("Ortak ağda Tailscale kullan. Yerel ağı yalnızca güvenilir bağlantılarda seç.")
    setup = tk.Frame(w,bg="#07191e")
    setup.pack(padx=24,pady=8)
    options = networks()
    selected = tk.StringVar(w,value=state["adapter"] if state else "Tailscale")
    duration = tk.StringVar(w,value=state["duration"] if state else DURATIONS[0])
    if not state:
        for title,var,values in (("Bağlantı",selected,["Tailscale"]+[n for n in options if n!="Tailscale"]),
                                  ("Erişim süresi",duration,DURATIONS)):
            tk.Label(setup,text=title,bg="#07191e",fg="#bed7db").pack(pady=4)
            ttk.Combobox(setup,textvariable=var,values=values,state="readonly",width=26).pack()
        tk.Label(setup,text="Ethernet MAC  ·  "+(ethernet_mac() or "Algılanamadı"),bg="#07191e",fg="#bed7db").pack(pady=8)
        tk.Button(setup,text="Eşleştirmeyi başlat",command=start,bg="#54f5ce",fg="#07191e").pack(pady=10)
    tk.Button(w,text="Bağlantıyı kes",command=stop,bg="#6f2130",fg="white").pack(side="bottom",pady=8)
    if state:
        start()


PAGE = """<!doctype html><html lang="tr"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Dex · Kumanda</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#061319;color:#eefcff;font:16px system-ui}
main{max-width:530px;margin:auto;padding:24px 17px 48px}
header,.row{display:flex;align-items:center;gap:8px;justify-content:space-between}
header{letter-spacing:4px;color:#59ebcd;font-size:22px;font-weight:700}
small{letter-spacing:1px;font-size:12px;color:#91b8bf}
section{background:#0c2029;border:1px solid #1b3942;border-radius:20px;padding:18px;margin:14px 0}
h2{font-size:17px;margin:0 0 14px}p{color:#b4cfd5;font-size:14px;line-height:1.5}
input,button{font:inherit;border:0;border-radius:12px;padding:13px;min-width:0;width:100%;margin:4px 0}
input{background:#04151b;color:white;border:1px solid #29515a}
button{background:#193942;color:#defcff;cursor:pointer}button:active{opacity:.65}
.primary{background:#59ebcd;color:#052027;font-weight:700}.danger{color:#ffacb0;background:#43242f}
#msg{position:sticky;top:4px;padding:12px;background:#102e34;border-left:3px solid #59ebcd}
.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:7px}
.grid button{font-size:15px;margin:0;text-align:left;overflow-wrap:anywhere}
.grid button:before{content:"↗";color:#59ebcd;margin-right:9px}
#stats{display:flex;gap:10px;flex-wrap:wrap;font-size:13px;color:#86dcca}
#msg{z-index:2} #expiry{font-size:12px;margin:0}
#login{border-top:1px solid #24505c;margin-top:12px;padding-top:10px}
#login a{display:block;color:#59ebcd;font-weight:bold;padding:8px 0}
summary{cursor:pointer} [hidden]{display:none!important}
</style><main><header>D.E.X <small>TELEFON KUMANDASI</small></header>
<p id="msg" role="status">Bağlantı bekleniyor</p>
<a hidden id="install" href="/Dex.apk" style="color:#59ebcd">Android için Dex’i indir ↓</a>
<form id="pair"><section><h2>Bilgisayarla eşleştir</h2><p>Dex’te F8 ile açtığın 8 haneli kodu gir.</p>
<input id="pin" inputmode="numeric" pattern="[0-9]{8}" maxlength="8" required placeholder="Eşleştirme kodu" autocomplete="off">
<button class="primary">Bağlan</button></section></form>
<div hidden id="panel"><p id="expiry"></p>
<section><h2>Bilgisayarım</h2><p id="stats"></p>
<button class="primary" data-a="wake">Bilgisayarı aç · Ekranı uyandır</button>
<button id="lock">Oturumu kilitle</button>
<div id="login" hidden><a id="remote">Windows App ile bağlan ↗</a><p id="help"></p></div>
</section>
<section><h2>Uygulama aç</h2><div class="grid" id="quick"></div>
<details id="more"><summary style="margin:15px 0">Diğer uygulamalar</summary>
<div id="catalog" class="grid"></div></details>
<p id="appsState">Uygulamalar aranıyor…</p></section>
<section><h2>Dex’e komut ver</h2><form id="cmd"><input id="text" placeholder="YouTube’da lo-fi aç" required maxlength="600">
<button class="primary">Bilgisayara gönder</button></form></section>
<section><h2>YouTube</h2><form id="video"><input id="query" placeholder="Video adı veya bağlantısı" required maxlength="600">
<button>Bilgisayarda oynat</button></form>
<div class="row"><button data-a="prev">Önceki</button><button data-a="play">▶ / Ⅱ</button><button data-a="next">Sonraki</button></div>
<div class="row"><button data-a="down">Ses −</button><button data-a="mute">Sessiz</button><button data-a="up">Ses +</button></div></section>
<section><h2>Bilgisayar</h2>
<button data-a="hibernate">Hazırda beklet</button><button data-a="restart">Yeniden başlat</button>
<button class="danger" data-a="off">Bilgisayarı kapat</button>
<p id="wol"></p></section><button data-a="disconnect">Bağlantıyı kes</button></div></main>
<script>
const el=id=>document.getElementById(id);
function session(token){
 if(!token)loaded=false;
 if(token)localStorage.setItem('dex',token);else localStorage.removeItem('dex');
 el('pair').hidden=!!token;el('panel').hidden=!token;
}
if(location.hostname.startsWith('100.')||location.hostname.endsWith('.ts.net'))el('install').hidden=false;
let busy=false,loaded=false;
function displayDesktop(info){
 const fields=[info.session,'RAM %'+info.ram];
 if(info.battery!=null)fields.push('Pil %'+info.battery);
 el('stats').textContent=fields.join('  ·  ');
 const canLogin=info.rdp&&location.hostname.startsWith('100.');
 el('remote').hidden=!canLogin;
 if(canLogin)el('remote').href='rdp://full%20address=s:'+location.hostname+':3389';
 el('help').textContent=canLogin?'Windows App açılmazsa PC adı olarak '+location.hostname+' gir. Windows hesabınla oturum aç. Fiziksel ekran kilitli kalır.':'Kilitli oturum için Windows kimlik doğrulaması gerekir. Uygulamaları yine de başlatabilirsin.';
 el('login').hidden=!canLogin&&info.session==='Oturum açık';
}
async function loadApps(){
 if(loaded)return;
 loaded=true;
 try{
 const res=await fetch('/control',{method:'POST',headers:{'Content-Type':'application/json',
 Authorization:'Bearer '+localStorage.getItem('dex')},body:JSON.stringify({action:'apps'}),signal:AbortSignal.timeout(15000)});
 const data=await res.json();
 if(!res.ok||!data.apps)throw Error();
 el('quick').replaceChildren();el('catalog').replaceChildren();
 data.apps.forEach((text,i)=>{
 const b=document.createElement('button');b.textContent=text;b.onclick=()=>send({action:'app',text});
 el(i<6?'quick':'catalog').appendChild(b);
 });
 el('more').hidden=data.apps.length<=6;
 el('appsState').textContent=data.apps.length?'':'Başlat menüsünde desteklenen uygulama bulunamadı.';
 el('appsState').hidden=!!data.apps.length;
 }catch{loaded=false;el('appsState').textContent='Uygulama listesi alınamadı. Sayfayı yenile.'}
}
el('lock').onclick=()=>{if(confirm('Windows oturumunu kilitlemek istiyor musun?'))send({action:'lock'})};

async function send(body,quiet=false){
 if(busy)return;
 busy=true;
 if(!quiet)el('msg').textContent='Gönderiliyor…';
 try{
 const res=await fetch('/control',{method:'POST',headers:{'Content-Type':'application/json',
 Authorization:'Bearer '+(localStorage.getItem('dex')||'')},body:JSON.stringify(body),signal:AbortSignal.timeout(20000)});
 const data=await res.json();
 if(!quiet||!res.ok)el('msg').textContent=data.message||'İstek reddedildi.';
 if(res.status===401||(res.ok&&body.action==='disconnect'))session('');
 if(data.token)session(data.token);
 if(data.desktop){displayDesktop(data.desktop);loadApps()}
 if(data.login)el('login').hidden=false;
 if(data.expiry)el("expiry").textContent="Erişim · "+data.expiry;
 if(data.mac)el('wol').textContent='Uyandırma için bu adresi telefonundaki Wake-on-LAN uygulamasına kaydet. Ethernet · '+data.mac+' · UDP 9';
 if(data.confirm){
 if(confirm(data.message+' Kaydedilmemiş işleri kontrol et.')){busy=false;return send({action:'confirm',confirm:data.confirm})}
 el('msg').textContent='İptal edildi.'}
 }catch{
 if(body.action==='disconnect'){
 session('');el('msg').textContent='Telefon anahtarı silindi. Bilgisayardan da F8 ile bağlantıyı kes.'
 }else el('msg').textContent='Dex’e erişilemiyor. Bağlantıyı ve F8 ekranını kontrol et.'
 }
 finally{busy=false}
}
el('pair').onsubmit=e=>{e.preventDefault();send({pin:el('pin').value});el('pin').value=''};
el('cmd').onsubmit=e=>{e.preventDefault();send({action:'command',text:el('text').value})};
el('video').onsubmit=e=>{e.preventDefault();send({action:'youtube',text:el('query').value})};
document.querySelectorAll('[data-a]').forEach(b=>b.onclick=()=>send({action:b.dataset.a}));
if(localStorage.getItem('dex')){session(localStorage.getItem('dex'));send({action:'status'})}
setInterval(()=>{if(!document.hidden&&localStorage.getItem('dex')&&!busy)send({action:'status'},true)},30000);
</script></html>"""
