"""Shared Dex-only commands. Never handle Windows power requests here."""
import re


def normalize_command(text):
    value = str(text or "").lower().replace("i\u0307", "i")
    value = value.translate(str.maketrans("çğıöşü", "cgiosu"))
    value = " ".join(re.sub(r"[,!?.…]+", " ", value).split())
    value = re.sub(r"^(?:deks|de x|de ks|d x)\b", "dex", value)
    return re.sub(r"^(?:dex|deks)(?=kapa(?:n|t)?$)", "dex ", value)


def is_dex_shutdown(text):
    value = normalize_command(text).replace("’", "").replace("'", "")
    value = re.sub(r"^dex i ", "dexi ", value)
    value = re.sub(r"^dex kap (an|at)$", r"dex kap\1", value)
    value = re.sub(r"\s+lutfen$", "", value)
    value = re.sub(r"\b(?:kapatir|kapatabilir) misin(?:iz)?$", "kapat", value)
    return bool(re.fullmatch(
        r"(?:(?:lutfen|hemen|artik|dex|dexi|kendini|uygulama|uygulamayi) )*"
        r"(?:kapat|kapa|kapatin|kapatilsin|kapansin|kapan|cik)", value))


def is_local_voice_shutdown(text):
    # Short Turkish Vosk utterances may start with "tex" instead of "Dex".
    return is_dex_shutdown(re.sub(r"^tex ", "dex ", normalize_command(text)))


def shutdown_dex(ui):
    ui.root.after(0, ui._shutdown)


def ambiguous_caption(text):
    value = normalize_command(text)
    return (not value or (not is_dex_shutdown(value)
            and not re.search(r"(?:ma|me|mi|mu|masin|mesin)\b", value)
            and bool(re.fullmatch(r"(?:[dt]e[skx][a-z]{0,6}|[dt]ex i)(?: [ckg][a-z]{1,7})?", value))))


def may_recheck_audio(text):
    value = normalize_command(text)
    if is_dex_shutdown(value) or len(value.split()) > 5:
        return False
    return not re.search(
        r"\b(?:yapma|dur|etme|istemi\w*|degil|hayir|iptal|vazgec|bilgisayar\w*|pc|"
        r"kapa\w*|cik\w*|kalmali|kal|deme|dedim|dedi\w*|ne|neden|nasil)\b", value)


def confirm_voice_shutdown(pcm):
    """Second reading of a short command in memory, without any network calls."""
    import json
    from actions.local_assistant import recognizer, transcribe
    engine = recognizer()
    first = transcribe(engine, pcm)
    final = json.loads(engine.FinalResult()).get("text", "")
    return is_local_voice_shutdown(f"{first} {final}".strip())
