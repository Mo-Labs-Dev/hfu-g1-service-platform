import asyncio
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services import speech_stream as ss  # noqa: E402


def test_splitter_cuts_sentences_but_not_abbreviations_or_numbers():
    sp = ss.SentenceSplitter()
    out = []
    for piece in ["Hello! I am G1, a humanoid robot", " made by Unitree. Prof. Müller works ",
                  "here, e.g. on 3.5 kg parts. ", "Short. And this one has no end"]:
        out += sp.feed(piece)
    assert out == ["Hello! I am G1, a humanoid robot made by Unitree.",
                   "Prof. Müller works here, e.g. on 3.5 kg parts.",
                   ]
    assert sp.flush() == "Short. And this one has no end"


def test_splitter_cuts_a_very_long_sentence_at_a_comma():
    sp = ss.SentenceSplitter(max_len=60)
    out = sp.feed("This is a rather long sentence, it keeps going and going, and it still has not ended yet ")
    assert out and out[0].endswith(",") and len(out[0]) <= 60


def test_clean_spoken():
    assert ss.clean_spoken("**Hello** 🤖 see https://hfu.de now") == "Hello see now"
    assert ss.clean_spoken("- first point") == "first point"
    assert ss.clean_spoken('{"answer": "Hi there') == "Hi there"


async def gen(pieces, delay=0.0, fail_after=None):
    for i, p in enumerate(pieces):
        if fail_after is not None and i >= fail_after:
            raise RuntimeError("stream broke")
        await asyncio.sleep(delay)
        yield p


def run(coro):
    return asyncio.run(coro)


def test_first_sentence_is_spoken_before_the_answer_is_finished():
    said = []
    t0 = time.monotonic()

    async def speak(s):
        said.append((round(time.monotonic() - t0, 2), s))
        return {"accepted": True, "ends_in_ms": 1500}

    pieces = ["Welcome to the HFU lab. ", "I can show you ", "the 3D printer ", "and the Yaskawa robot. ",
              "Just ask me!"]
    res = run(ss.stream_and_speak(gen(pieces, delay=0.2), speak))
    assert res["sentences"] == 3 and res["speech_accepted"] and res["speech_ends_in_ms"] == 1500
    assert said[0][1] == "Welcome to the HFU lab."
    assert said[0][0] < 0.5                    # spoken after the first piece, not after all five (1.0 s)
    assert res["answer"].startswith("Welcome") and res["answer"].endswith("Just ask me!")


def test_reasoning_leak_stops_and_nothing_spoken_falls_back():
    async def speak(s):
        return {"accepted": True}

    with pytest.raises(ss.NothingSpoken):
        run(ss.stream_and_speak(gen(["Let me think about what the user asked. ", "Hi."]), speak))
    res = run(ss.stream_and_speak(gen(["Hello there, nice to meet you. ", "Let me think about it more. "]), speak))
    assert res["answer"] == "Hello there, nice to meet you."


def test_broken_stream_after_speaking_keeps_what_was_said():
    async def speak(s):
        return {"accepted": True}

    res = run(ss.stream_and_speak(gen(["Hello there, nice to meet you. ", "more"], fail_after=1), speak))
    assert res["answer"] == "Hello there, nice to meet you."
    with pytest.raises(ss.NothingSpoken):
        run(ss.stream_and_speak(gen(["Hello"], fail_after=0), speak))


def test_answer_is_capped_and_speaker_errors_do_not_break_the_text():
    async def speak(s):
        raise RuntimeError("bridge down")

    pieces = ["This is sentence number one here. "] * 30
    res = run(ss.stream_and_speak(gen(pieces), speak, max_chars=120))
    assert len(res["answer"]) <= 120 and res["speech_error"] == "bridge down"
