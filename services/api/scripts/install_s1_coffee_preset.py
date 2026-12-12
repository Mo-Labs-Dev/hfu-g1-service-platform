#!/usr/bin/env python3
"""Station S1 (coffee machine): machine photo + marked parts, and pointing markers in the S1 explanation.

  cd ~/Documents/Projekte/hfu-g1-studio/services/api && python3 scripts/install_s1_coffee_preset.py

- Copies presets/objects/S1 (photo from G1's webcam, 9 parts) to data/objects/S1 - only if S1 has no
  machine photo yet (use --force to replace).
- Adds [P] markers to the S1 explanation (DE + EN) without changing a single spoken word; a backup of
  data/study.json is written first. Sentences that were already changed or are missing are skipped.
"""
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from app.services import object_service as obj  # noqa: E402
from app.services import study_service as ss  # noqa: E402

FORCE = "--force" in sys.argv
# (sentence start, marker) - the marker goes at the end of that sentence
MARKS = {
    "de": [("Unsere erste Station ist eine Siebträger-Kaffeemaschine", "[P]"),
           ("Sie bereiten Espresso zu, indem heißes Wasser", "[P:Brühgruppe]"),
           ("Dazu gehört zum Beispiel, den Siebträger zu säubern", "[P:Dampflanze]"),
           ("Welcher Knopf ist der richtige", "[P:Display]"),
           ("Wer sie trägt, sieht die einzelnen Schritte direkt an der Maschine", "[P:Brühgruppe]"),
           ("Hier richtet man die Kamera auf die Maschine", "[P]")],
    "en": [("Our first station is a portafilter espresso machine", "[P]"),
           ("They make espresso by pressing hot water", "[P:Brühgruppe]"),
           ("This includes, for example, cleaning the portafilter", "[P:Dampflanze]"),
           ("Which button is the right one", "[P:Display]"),
           ("Whoever wears them sees each step directly on the machine", "[P:Brühgruppe]"),
           ("Here you point the camera at the machine", "[P]")],
}


def mark(text: str, marks) -> tuple[str, list]:
    done = []
    for start, m in marks:
        i = text.find(start)
        if i < 0:
            continue
        ends = [text.find(c, i) for c in ".?!"]
        ends = [e for e in ends if e >= 0]
        if not ends:
            continue
        e = min(ends)
        if "[P" in text[i:e + 1] or text[e + 1:e + 4].strip().startswith("[P"):
            continue
        text = text[:e] + " " + m + text[e:]
        done.append(m)
    return text, done


def main():
    dst = obj._sdir("S1")
    if obj.load_meta("S1")["refs"] and not FORCE:
        print("S1 already has a machine photo - kept (use --force to replace)")
    else:
        shutil.rmtree(dst, ignore_errors=True)
        shutil.copytree(os.path.join(HERE, "presets", "objects", "S1"), dst)
        print("ok   S1 machine photo + parts:", ", ".join(p["name"] for p in obj.load_meta("S1")["parts"]))
    cfg = ss.load_config()
    if os.path.exists(ss.CONFIG_FILE):
        bk = ss.CONFIG_FILE + time.strftime(".bak-%Y%m%d-%H%M%S")
        shutil.copy2(ss.CONFIG_FILE, bk)
        print("ok   backup", os.path.basename(bk))
    de, d1 = mark(cfg["stations"]["S1"].get("explain", ""), MARKS["de"])
    cfg["stations"]["S1"]["explain"] = de
    en_st = cfg.get("en", {}).get("stations", {}).get("S1")
    d2 = []
    if en_st is not None:
        en, d2 = mark(en_st.get("explain", ""), MARKS["en"])
        en_st["explain"] = en
    ss.save_config(cfg)
    print(f"ok   markers added: DE {len(d1)}, EN {len(d2)}  (spoken words unchanged)")
    print("Next: Studio > Study > Machines & body language > S1 > 'Test camera now', then 'Point now'.")


if __name__ == "__main__":
    main()
