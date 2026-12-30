"""Generate the changelog from the public Git history."""
import json
import subprocess
from pathlib import Path
from updates import MARKER


def git(*args):
    return subprocess.check_output(["git",*args], encoding="utf8",errors="replace").strip()


def notes():
    previous = git("tag","--merged","HEAD","--list","dex-1.1.*","--sort=-version:refname").splitlines()
    base = previous[0] if previous else git("rev-parse","HEAD^")
    changes = git("log","--no-merges","--format=• %s",base+"..HEAD")
    patch = git("diff","--no-ext-diff","--no-color","--unified=2",base,"HEAD","--",
                "*.py","*.cs","*.java","*.spec","*.md","*.yml","requirements.txt","core/prompt.txt")
    info=json.loads(Path("release_notes.json").read_text("utf8"))
    changed = git("diff","--name-only",base,"HEAD","--","release_notes.json")
    intro = info["notes"] if changed or not previous else ""
    body = (intro+"\n\n"+changes).strip() or "Dex masaüstü sürümü güncellendi."
    snippet=patch or info["code"]
    if len(snippet)>26000:
        snippet=snippet[:26000]+"\n… Devamı GitHub sürümünde."
    link="https://github.com/AhmetDedee/Dex-Assistant/compare/"+git("rev-parse",base)+"..."+git("rev-parse","HEAD")
    return body[:7000]+MARKER+"```diff\n"+snippet+"\n```\n\n"+link+"\n"


if __name__=="__main__":
    Path("Yayin/release.md").write_text(notes(),encoding="utf8")
