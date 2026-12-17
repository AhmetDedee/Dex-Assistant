import shutil
import subprocess
from pathlib import Path


def write_code_file(file_path: str, code: str, open_in_editor: bool = False) -> str:
    if not file_path:
        return "Dosya yolu belirtilmedi."
    if code is None:
        return "Kod içeriği belirtilmedi."

    target = Path(file_path).expanduser()
    if not target.is_absolute():
        target = Path.cwd() / target

    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(str(code), encoding="utf-8")
    except Exception as e:
        return f"Dosya yazılamadı: {e}"

    result = f"Kod dosyası kaydedildi: {target}"

    if open_in_editor:
        code_exe = shutil.which("code")
        if code_exe:
            try:
                subprocess.Popen([code_exe, str(target)], shell=False)
                result += " ve VS Code'da açıldı."
            except Exception as e:
                result += f" ancak VS Code açılamadı: {e}"
        else:
            result += " ancak VS Code yürütülebilir bulunamadı."

    return result
