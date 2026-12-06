"""
G1 brain v2 - the local language model decides WHAT a visitor wants, then the normal, checked
services do it. The model never moves the robot itself: it only picks one skill from a fixed
list, and every skill goes through the same safety gates as the app and Studio.

  skills   guide  "take me to the 3D printer"         -> autonomous walk to a map destination
           where  "where is the kitchen?"             -> says it and OFFERS to walk there
                                                          ("Shall I take you?" -> "yes" -> guide)
           dance  "can you dance?"                    -> a dance (only when the Robot Show is ON)
           gesture "wave to me", "give me five"       -> a safe gesture (Robot Show rules)
           look   "what do you see?"                  -> camera description
           chat   everything else                     -> spoken answer (talk while thinking)
  offline  everything runs on the Thor (Ollama); if the model is slow or unsure -> chat.

Pure parts (tested): build_prompt, parse_decision, Router (llm + actions injected).
"""
from __future__ import annotations

import json
import re
import time

SKILLS = ("guide", "where", "dance", "gesture", "look", "chat")
GESTURES = {"high_wave": ("wave", "winken"), "face_wave": ("friendly wave", "freundlich winken"),
            "clap": ("clap", "klatschen"), "heart": ("heart", "Herz"), "two_hand_kiss": ("flying kiss", "Luftkuss"),
            "shake_hand": ("handshake", "Hand schütteln"), "high_five": ("high five", "abklatschen")}
OFFER_S = 25.0
YES = re.compile(r"^(yes|yeah|yep|sure|ok(ay)?|please|gladly|of course|let'?s go|go|ja|gerne|gern|klar|bitte|"
                 r"na klar|ok gerne|ja bitte|jawohl|los geht'?s)\b", re.IGNORECASE)
NO = re.compile(r"^(no|nope|not now|no thanks|nein|lieber nicht|jetzt nicht|nein danke)\b", re.IGNORECASE)


def build_prompt(destinations: list[dict], dances: list[dict]) -> str:
    dest = "; ".join(f'{d["name"]} = {d.get("title_en") or d["name"]} / {d.get("title_de") or ""}'
                     for d in destinations) or "(none)"
    dan = "; ".join(f'{d["name"]} = {d.get("title_en") or d["name"]}' for d in dances) or "(none)"
    ges = "; ".join(f"{k} = {en}" for k, (en, _de) in GESTURES.items())
    return (
        "You route what a visitor says to the humanoid robot G1 to exactly ONE skill.\n"
        "Skills:\n"
        "- guide: the visitor clearly asks to be TAKEN / brought / guided somewhere. target = destination key.\n"
        "- where: the visitor asks WHERE a place is or how to get there, without asking to be taken. "
        "target = destination key.\n"
        "- dance: the visitor asks G1 to dance. target = dance key, or \"\" for any.\n"
        "- gesture: the visitor asks for a wave, clap, heart, kiss, handshake or high five. target = gesture key.\n"
        "- look: the visitor asks what G1 sees / what is in front of it.\n"
        "- chat: anything else (questions, small talk, facts about the lab, unclear requests).\n"
        f"Destinations: {dest}\nDances: {dan}\nGestures: {ges}\n"
        "Use only keys from these lists. If a place is not in the destinations list, use chat. "
        "If unsure, use chat. The visitor may speak English or German.\n"
        'Return JSON: {"skill": "...", "target": "..."}'
    )


def parse_decision(raw: str, destinations: list[dict], dances: list[dict]) -> dict:
    """Model output -> {"skill", "target"}; anything invalid becomes chat."""
    try:
        d = json.loads(raw) if isinstance(raw, str) else dict(raw)
    except (ValueError, TypeError):
        return {"skill": "chat", "target": ""}
    skill = str(d.get("skill", "chat")).strip().lower()
    target = str(d.get("target", "") or "").strip()
    if skill not in SKILLS:
        return {"skill": "chat", "target": ""}
    if skill in ("guide", "where"):
        names = {x["name"] for x in destinations}
        if target not in names:
            low = target.lower()
            hit = next((x["name"] for x in destinations
                        if low and low in {str(x.get(k, "")).lower() for k in ("name", "title_en", "title_de")}), None)
            if hit is None:
                return {"skill": "chat", "target": ""}
            target = hit
    if skill == "dance" and target and target not in {x["name"] for x in dances}:
        target = ""
    if skill == "gesture" and target not in GESTURES:
        return {"skill": "chat", "target": ""}
    return {"skill": skill, "target": target}


def _title(dest: dict, de: bool) -> str:
    return (dest.get("title_de") if de else dest.get("title_en")) or dest.get("title_en") or dest["name"].replace("_", " ")


class Router:
    """llm(system_prompt, text) -> raw JSON string (or raises). actions: object with
    destinations(), dances(), goto(name, lang) -> (ok, msg), dance(name) -> (ok, msg),
    gesture(key) -> (ok, msg), look(text, lang) -> str."""

    def __init__(self, llm, actions, clock=time.monotonic):
        self.llm, self.actions, self.clock = llm, actions, clock
        self.offer: dict | None = None           # {"name", "until"} after "Shall I take you there?"
        self.last = {}

    # ---------------------------------------------------------------- offers
    def answer_offer(self, text: str, lang: str) -> str | None:
        """'yes' / 'no' right after "Shall I take you there?" -> reply, else None."""
        off = self.offer
        if off is None or self.clock() > off["until"]:
            self.offer = None
            return None
        t = text.strip().lower()
        de = lang == "de"
        if YES.search(t):
            self.offer = None
            text, ok = self._guide(off["name"], lang)
            self._said_by_service = ok
            return text
        if NO.search(t):
            self.offer = None
            return "Alles klar. Fragen Sie mich gerne etwas anderes." if de else "Alright. Ask me anything else."
        return None

    # ---------------------------------------------------------------- main
    def handle(self, text: str, lang: str) -> dict:
        """-> {"handled": True, "reply", "skill"} or {"handled": False, "skill": "chat"}"""
        self._said_by_service = False
        reply = self.answer_offer(text, lang)
        if reply is not None:
            return {"handled": True, "reply": reply, "skill": "offer", "say": not self._said_by_service}
        dests, dances = self.actions.destinations(), self.actions.dances()
        try:
            raw = self.llm(build_prompt(dests, dances), text)
            dec = parse_decision(raw, dests, dances)
        except Exception as exc:
            self.last = {"text": text, "error": str(exc)[:120]}
            return {"handled": False, "skill": "chat", "error": str(exc)}
        self.last = {"text": text, **dec}
        de = lang == "de"
        s, target = dec["skill"], dec["target"]
        if s == "chat":
            return {"handled": False, "skill": "chat"}
        if s == "guide":
            text, ok = self._guide(target, lang)
            return {"handled": True, "skill": s, "reply": text, "say": not ok}   # the walk announces itself
        if s == "where":
            d = next(x for x in dests if x["name"] == target)
            self.offer = {"name": target, "until": self.clock() + OFFER_S}
            t = _title(d, de)
            return {"handled": True, "skill": s, "reply":
                    (f"{t} ist hier bei uns im Labor. Soll ich Sie hinbringen?" if de
                     else f"The {t} is here in our lab. Shall I take you there?")}
        if s == "dance":
            ok, msg = self.actions.dance(target)
            if ok:
                return {"handled": True, "skill": s, "reply": "Sehr gerne! Bitte etwas Abstand." if de
                        else "With pleasure! Please give me a little space."}
            return {"handled": True, "skill": s, "reply": (f"Tanzen geht gerade nicht: {msg}" if de
                                                           else f"I can't dance right now: {msg}")}
        if s == "gesture":
            ok, msg = self.actions.gesture(target)
            en, gde = GESTURES[target]
            if ok:
                return {"handled": True, "skill": s, "reply": "Gerne!" if de else "Sure!"}
            return {"handled": True, "skill": s, "reply": (f"{gde.capitalize()} geht gerade nicht: {msg}" if de
                                                           else f"I can't do a {en} right now: {msg}")}
        if s == "look":
            return {"handled": True, "skill": s, "reply": self.actions.look(text, lang), "speak_s": 6.0,
                    "say": False}                                            # the camera service speaks
        return {"handled": False, "skill": "chat"}

    def _guide(self, name: str, lang: str) -> tuple[str, bool]:
        de = lang == "de"
        d = next((x for x in self.actions.destinations() if x["name"] == name), {"name": name})
        t = _title(d, de)
        ok, msg = self.actions.goto(name, lang)
        if ok:
            return (f"Gerne. Bitte folgen Sie mir zu {t}." if de else f"Sure. Please follow me to the {t}."), True
        return (f"Ich kann Sie gerade nicht hinbringen: {msg}" if de
                else f"I can't take you there right now: {msg}"), False
