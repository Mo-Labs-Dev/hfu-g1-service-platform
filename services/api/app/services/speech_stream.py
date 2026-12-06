"""
Talk while thinking: the chat model's answer is spoken sentence by sentence while the rest is
still being generated, so G1 starts talking after the FIRST sentence instead of after the whole
answer (typically 1-2 s instead of 4-8 s).

Pure parts (tested): SentenceSplitter, clean_spoken, looks_like_reasoning, stream_and_speak().
The chat stream and the speaker are injected (interaction_service wires Ollama + the voice bridge).
"""
from __future__ import annotations

import asyncio
import re

ABBREV = {"dr", "mr", "mrs", "ms", "prof", "e.g", "i.e", "z.b", "bzw", "usw", "ca", "nr", "st", "vs",
          "etc", "d.h", "u.a", "inkl", "evtl", "ggf", "sog", "hr", "fr"}
MIN_SENTENCE = 18          # chars: very short pieces wait for more text (natural rhythm)
MAX_SENTENCE = 200         # chars: a long sentence is cut at a comma so speech can start
REASONING = (
    r"\bthe (user|visitor|guest|person) (has |had |just |now )*(said|says|asked|asks|wants|greeted|selected|"
    r"introduced|chose|is asking|might|seems)\b",
    r"\blet me (think|recall|consider|analy[sz]e)\b",
    r"\b(i|we) (should|must|need to|have to) (respond|answer|reply|greet|say|ask|mention|state|explain|"
    r"introduce|follow|use|keep it)\b",
    r"\bfirst,? (i|we) (should|need|must)\b",
    r"\bso (i|we) (must|should|need to)\b",
    r"\bmy (reasoning|analysis|thought process)\b",
    r"\bwe are in a conversation\b",
    r"\bwe are g1\b",
    r"\b(the )?\w+ rule (says|said|requires)\b",
    r"\baccording to the (rules?|instructions?|system( prompt)?)\b",
    r"\b(system prompt|the instructions say)\b",
    r"\bwe don'?t (have|know) (a|their|the visitor'?s) name\b",
    # German
    r"\bder (besucher|nutzer|benutzer) hat (gerade |eben )*(gesagt|gefragt|gewählt|begrüßt)\b",
    r"\b(ich|wir) (muss|müssen|sollte|sollten) (antworten|begrüßen|erwähnen|erklären)\b",
    r"\blaut (der )?(regel|anweisung)\b",
    r"<think>", r"</think>",
)
_EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿️]")
_URL = re.compile(r"https?://\S+|www\.\S+")


def looks_like_reasoning(text: str) -> bool:
    return any(re.search(p, text, re.IGNORECASE) for p in REASONING)


def clean_spoken(text: str) -> str:
    """What may be spoken: no markdown, emojis, URLs, list marks, JSON braces."""
    t = _URL.sub("", text)
    t = _EMOJI.sub("", t)
    t = re.sub(r"[*_#`>|]+", "", t)
    t = re.sub(r"^\s*(?:[-•]|\d+[.)])\s+", "", t)          # list marks at the start
    t = t.replace("{", "").replace("}", "")
    t = re.sub(r'^"?answer"?\s*:\s*"?', "", t, flags=re.IGNORECASE)   # a model slipping into JSON
    t = t.strip().strip('"').strip()
    return re.sub(r"\s+", " ", t)


class SentenceSplitter:
    """feed(text) -> finished sentences; flush() -> the rest."""

    def __init__(self, min_len: int = MIN_SENTENCE, max_len: int = MAX_SENTENCE):
        self.buf = ""
        self.min_len, self.max_len = min_len, max_len

    def _is_abbrev(self, upto: int) -> bool:
        m = re.search(r"([A-Za-zÄÖÜäöüß.]+)\.$", self.buf[:upto + 1])
        if not m:
            return False
        word = m.group(1).lower().rstrip(".")
        return word in ABBREV or len(word) == 1            # "z." / initials

    def feed(self, text: str) -> list[str]:
        self.buf += text
        out = []
        while True:
            cut = None
            for m in re.finditer(r"[.!?…]+[\"')\]]?(?=\s)", self.buf):
                end = m.end()
                if end < self.min_len:
                    continue
                if m.group(0).startswith(".") and len(m.group(0)) == 1 and self._is_abbrev(m.start()):
                    continue
                cut = end
                break
            if cut is None and len(self.buf) > self.max_len:
                comma = self.buf.rfind(", ", 0, self.max_len)
                cut = comma + 1 if comma > self.min_len else None
            if cut is None:
                return out
            piece, self.buf = self.buf[:cut].strip(), self.buf[cut:].lstrip()
            if piece:
                out.append(piece)

    def flush(self) -> str:
        rest, self.buf = self.buf.strip(), ""
        return rest


class NothingSpoken(RuntimeError):
    """The stream failed before the first sentence - the caller may fall back."""


async def stream_and_speak(chunks, speak, max_chars: int = 450, on_sentence=None) -> dict:
    """chunks: async iterator of text pieces from the chat model.
    speak(sentence) -> awaitable dict from the voice bridge ({"accepted", "ends_in_ms"} or raises).
    Sentences are spoken in order by a separate task, so reading the model never waits for TTS.
    Returns {"answer", "sentences", "speech_accepted", "speech_error", "speech_ends_in_ms"}."""
    split = SentenceSplitter()
    q: asyncio.Queue = asyncio.Queue()
    spoken: list[str] = []
    result = {"speech_accepted": False, "speech_error": None, "speech_ends_in_ms": None}

    async def speaker():
        while True:
            s = await q.get()
            if s is None:
                return
            try:
                r = await speak(s) or {}
                result["speech_accepted"] = result["speech_accepted"] or bool(r.get("accepted", True))
                if isinstance(r.get("ends_in_ms"), int):
                    result["speech_ends_in_ms"] = r["ends_in_ms"]
            except Exception as exc:                       # robot speaker gone: keep the text answer
                result["speech_error"] = str(exc)
            if on_sentence is not None:
                try:
                    on_sentence(" ".join(spoken), result["speech_ends_in_ms"])
                except Exception:
                    pass

    task = asyncio.create_task(speaker())
    total = 0
    stopped = False

    def take(sentence: str) -> bool:
        """False = stop reading (reasoning leak or long enough)."""
        nonlocal total
        if looks_like_reasoning(sentence):
            return False
        s = clean_spoken(sentence)
        if not s:
            return True
        if total and total + len(s) > max_chars:
            return False
        spoken.append(s)
        total += len(s) + 1
        q.put_nowait(s)
        return total < max_chars

    try:
        async for piece in chunks:
            for sentence in split.feed(piece):
                if not take(sentence):
                    stopped = True
                    break
            if stopped:
                break
        if not stopped:
            rest = split.flush()
            if rest:
                take(rest)
    except Exception as exc:
        if not spoken:
            q.put_nowait(None)
            await task
            raise NothingSpoken(str(exc)) from exc
    q.put_nowait(None)
    await task
    if not spoken:
        raise NothingSpoken("the model returned nothing to say")
    return {"answer": " ".join(spoken), "sentences": len(spoken), **result}
