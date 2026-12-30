"""Nonblocking Windows release notifications. All widgets run on the Tk thread."""
import queue
import threading
import tkinter as tk
import webbrowser
from tkinter import scrolledtext, ttk

BG = "#081719"
MINT = "#5fe5cf"
TEXT = "#e5f7f6"


class UpdateCenter:
    def __init__(self, ui, source):
        self.ui, self.source = ui, source
        self.root = ui.root
        self.window = None
        self.busy = False
        self.events = queue.Queue()
        self.root.after(120, self._poll)
        self.root.after(3000, self.check)

    def _poll(self):
        try:
            for _ in range(25):
                callback, value = self.events.get_nowait()
                callback(value)
        except queue.Empty:
            pass
        finally:
            self.root.after(120, self._poll)

    def _run(self, job, done, fail):
        self.busy = True
        def work():
            try:
                result = job()
            except Exception as error:
                self.events.put((fail, error))
            else:
                self.events.put((done, result))
        threading.Thread(target=work, daemon=True, name="DexRelease").start()

    def check(self, manual=False):
        if self.window and self.window.winfo_exists():
            self.window.lift()
            return
        if self.busy:
            return
        if self.ui.local_only:
            if manual:
                self.ui.write_log("SYS: Güncellemeleri kontrol etmek için otomatik moda geç.")
            return
        if manual:
            self.ui.write_log("SYS: Yeni Dex sürümü aranıyor…")
        def checked(release):
            self.busy = False
            if self.ui.local_only:
                return
            if release:
                self.show(release)
            elif manual:
                self.ui.write_log(f"SYS: Dex {self.source.VERSION} güncel.")
        def failed(error):
            self.busy = False
            msg = "Güncelleme bilgileri alınamadı. Mevcut sürüm kullanılmaya devam ediyor."
            self.ui.write_debug(msg + " " + type(error).__name__)
            if manual:
                self.ui.write_log("SYS: " + msg)
        self._run(lambda: self.source.check(manual), checked, failed)

    def show(self, release):
        win = self.window = tk.Toplevel(self.root)
        win.title("Dex  •  Güncelleme merkezi")
        win.configure(bg=BG)
        w = min(700, win.winfo_screenwidth()-60)
        h = min(590, win.winfo_screenheight()-100)
        win.geometry(f"{w}x{h}+{(win.winfo_screenwidth()-w)//2}+{(win.winfo_screenheight()-h)//2}")
        win.minsize(min(w,500),min(h,420))
        win.lift()
        def label(text,size,color=TEXT,bold=False):
            return tk.Label(win,text=text,fg=color,bg=BG,anchor="w",
                            font=("Segoe UI",size,"bold" if bold else "normal"))
        def button(parent,text,fn,primary=False):
            return tk.Button(parent,text=text,command=fn,cursor="hand2",relief="flat",bd=0,
                             font=("Segoe UI",10,"bold"),padx=14,pady=8,
                             bg=MINT if primary else "#153439",fg=BG if primary else TEXT)
        label("D E X     /     GÜNCELLEME",10,MINT,True).pack(fill="x",padx=24,pady=(18,4))
        label("Yeni sürüm hazır",21,TEXT,True).pack(fill="x",padx=24)
        label(f"{self.source.VERSION}    →    {release['version']}      •      {release['date']}",11,MINT).pack(fill="x",padx=24,pady=(2,12))
        bar=tk.Frame(win,bg=BG)
        bar.pack(fill="x",side="bottom",padx=24,pady=(10,20))
        self.status=label("Mevcut sürümünü kullanmaya devam edebilirsin.",10,"#b2ccc9")
        self.status.configure(wraplength=w-60,justify="left")
        self.status.pack(fill="x",side="bottom",padx=24,pady=(8,0))
        if self.source.installed():
            self.status.configure(text=f"{release['size']/1048576:.1f} MB  •  Kurulumdan sonra Dex yeniden başlayacak.")
        self.progress=ttk.Progressbar(win, maximum=100)
        self.progress.pack(fill="x",side="bottom",padx=24)
        tabs=tk.Frame(win,bg=BG)
        tabs.pack(fill="x",padx=24)
        box=scrolledtext.ScrolledText(win,wrap="word",bg="#0e2427",fg=TEXT,padx=15,pady=14,
                                     relief="flat",selectbackground="#28645e",spacing3=5)
        box.pack(fill="both",expand=True,padx=24,pady=(6,12))
        def display(key):
            box.configure(state="normal",font=("Consolas",10) if key=="code" else ("Segoe UI",11))
            box.delete("1.0","end")
            box.insert("1.0",release[key])
            box.configure(state="disabled")
            for k,tab in buttons.items():
                tab.configure(fg=MINT if k==key else TEXT)
        buttons={}
        for key,name in (("notes","Yama notları"),("code","Kod değişiklikleri")):
            buttons[key]=button(tabs,name,lambda k=key: display(k))
            buttons[key].pack(side="left",padx=(0,5))
        button(tabs,"GitHub ↗",lambda:webbrowser.open(self.source.PROJECT)).pack(side="right")
        display("notes")
        def close():
            if not self.busy:
                win.destroy()
                self.window=None
        def decline():
            try:
                self.source.decline(release["version"])
            except OSError:
                self.status.configure(text="Tercih kaydedilemedi. Pencereyi kapatabilirsin.")
                return
            close()
        win.protocol("WM_DELETE_WINDOW",close)
        win.bind("<Escape>",lambda _:close())
        self.decline_button=button(bar,"Reddet",decline)
        self.decline_button.pack(side="left")
        self.accept_button=button(bar,"Güncelle" if self.source.installed() else "GitHub’dan indir",lambda:self.accept(release),True)
        self.accept_button.pack(side="right")
        self.later_button=button(bar,"Daha sonra",close)
        self.later_button.pack(side="right",padx=8)

    def accept(self, release):
        if self.busy:
            return
        if not self.source.installed():
            webbrowser.open(self.source.PROJECT+"/releases/tag/dex-"+release["version"])
            return
        if self.ui.local_only:
            self.status.configure(text="İndirme için otomatik moda geç.")
            return
        for b in (self.accept_button,self.later_button,self.decline_button):
            b.configure(state="disabled")
        self.status.configure(text="Güncelleme indiriliyor…")
        def progress(value):
            self.events.put((self.show_progress,value))
        def failed(error):
            self.busy=False
            self.status.configure(text="İndirme veya doğrulama başarısız. Mevcut sürüm korunuyor.")
            self.ui.write_debug("Güncelleme: "+type(error).__name__)
            self.progress.configure(value=0)
            for b in (self.accept_button,self.later_button,self.decline_button):
                b.configure(state="normal")
        def finish(_):
            self.status.configure(text="Paket doğrulandı. Dex yeniden başlatılıyor…")
            self.ui._shutdown()
        self._run(lambda:self.source.install(release,progress),finish,failed)

    def show_progress(self,value):
        self.progress.configure(value=value)
        self.status.configure(text=f"İndiriliyor   %{value}" if value<100 else "Paket doğrulanıyor…")
