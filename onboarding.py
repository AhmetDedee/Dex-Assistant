"""First launch. Do not start the microphone before the user continues."""
import tkinter as tk
from tkinter import messagebox
import webbrowser

from app_config import clean_gemini_key, load_app_config, save_app_config


def welcome():
    cfg = load_app_config()
    if cfg.get("setup_done") or cfg.get("gemini_api_key"):
        return True
    root = tk.Tk()
    root.title("Dex • İlk kurulum")
    bg = "#081b20"
    root.configure(bg=bg, padx=28, pady=24)
    finished = False

    def finish(local=False):
        nonlocal finished
        key = "" if local else entry.get().strip()
        try:
            key = clean_gemini_key(key)
        except ValueError as error:
            messagebox.showwarning("Dex", str(error))
            return
        if not local and not key:
            messagebox.showwarning("Dex", "Gemini API anahtarını kontrol et.")
            return
        try:
            save_app_config(dict(gemini_api_key=key, local_only=local, setup_done=True))
        except Exception:
            messagebox.showerror("Dex", "Ayar kaydedilemedi. Klasörün yazma iznini kontrol et.")
            return
        finished = True
        root.destroy()

    def label(text, size=11, color="#d9ebee"):
        tk.Label(root, text=text, bg=bg, fg=color, font=("Segoe UI", size),
                 justify="left", wraplength=450).pack(anchor="w", pady=6)

    label("Dex’e hoş geldin", 20, "#63eacb")
    label("Çevrimiçi modda mikrofon sesi ve isteklerin Gemini’ye gönderilir. Ekran analizi istediğinde ekran görüntüsü de paylaşılır.")
    label("Gemini API anahtarı")
    entry = tk.Entry(root, show="•", width=40, font=("Segoe UI", 13))
    entry.pack(fill="x", ipady=6)
    entry.focus_set()
    tk.Button(root, text="Google AI Studio’dan anahtar al", bg=bg, fg="#63eacb",
              bd=0, cursor="hand2", command=lambda: webbrowser.open("https://aistudio.google.com/apikey")).pack(anchor="w", pady=10)
    tk.Button(root, text="Kaydet ve başlat", bg="#63eacb", bd=0, command=finish).pack(fill="x", ipady=8)
    tk.Button(root, text="Anahtarsız yerel mod", bg="#12343a", fg="white",
              bd=0, command=lambda: finish(True)).pack(fill="x", ipady=8, pady=8)
    root.bind("<Return>", lambda e: finish())
    root.mainloop()
    return finished
