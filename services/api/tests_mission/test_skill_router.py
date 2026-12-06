import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services import skill_router as sr  # noqa: E402

DESTS = [{"name": "printer", "title_en": "3D printer", "title_de": "3D-Drucker"},
         {"name": "kitchen", "title_en": "kitchen", "title_de": "Küche"}]
DANCES = [{"name": "party", "title_en": "Party"}]


class Actions:
    def __init__(self):
        self.calls = []

    def destinations(self):
        return DESTS

    def dances(self):
        return DANCES

    def goto(self, name, lang):
        self.calls.append(("goto", name))
        return True, ""

    def dance(self, name):
        self.calls.append(("dance", name))
        return False, "the Robot Show is off"

    def gesture(self, key):
        self.calls.append(("gesture", key))
        return True, ""

    def look(self, text, lang):
        return "I see a table."


class Clock:
    t = 0.0

    def __call__(self):
        return self.t


def llm_says(obj):
    return lambda prompt, text: json.dumps(obj)


def test_prompt_lists_only_known_keys():
    p = sr.build_prompt(DESTS, DANCES)
    assert "printer = 3D printer / 3D-Drucker" in p and "party = Party" in p and "high_five" in p


def test_parse_decision_falls_back_to_chat():
    assert sr.parse_decision("not json", DESTS, DANCES)["skill"] == "chat"
    assert sr.parse_decision('{"skill": "fly"}', DESTS, DANCES)["skill"] == "chat"
    assert sr.parse_decision('{"skill": "guide", "target": "moon"}', DESTS, DANCES)["skill"] == "chat"
    # a title instead of the key is mapped back
    assert sr.parse_decision('{"skill": "guide", "target": "3D printer"}', DESTS, DANCES) == \
        {"skill": "guide", "target": "printer"}
    assert sr.parse_decision('{"skill": "dance", "target": "tango"}', DESTS, DANCES) == {"skill": "dance", "target": ""}
    assert sr.parse_decision('{"skill": "gesture", "target": "backflip"}', DESTS, DANCES)["skill"] == "chat"


def test_take_me_walks_and_where_offers_first():
    a = Actions()
    r = sr.Router(llm_says({"skill": "guide", "target": "printer"}), a)
    out = r.handle("bring me to the printer please", "en")
    assert out["handled"] and a.calls == [("goto", "printer")] and "follow me" in out["reply"]

    a2, clock = Actions(), Clock()
    r2 = sr.Router(llm_says({"skill": "where", "target": "kitchen"}), a2, clock)
    out = r2.handle("wo ist die küche?", "de")
    assert "Soll ich Sie hinbringen" in out["reply"] and a2.calls == []       # nothing moves yet
    out = r2.handle("ja gerne", "de")
    assert out["skill"] == "offer" and a2.calls == [("goto", "kitchen")]


def test_offer_expires_and_no_declines():
    a, clock = Actions(), Clock()
    r = sr.Router(llm_says({"skill": "where", "target": "kitchen"}), a, clock)
    r.handle("where is the kitchen", "en")
    assert "Ask me anything else" in r.handle("no thanks", "en")["reply"] and a.calls == []
    r.handle("where is the kitchen", "en")
    clock.t += 60
    r.llm = llm_says({"skill": "chat", "target": ""})
    assert r.handle("yes", "en")["handled"] is False and a.calls == []           # too late: just chat


def test_dance_refusal_and_gesture_and_chat():
    a = Actions()
    out = sr.Router(llm_says({"skill": "dance", "target": "party"}), a).handle("can you dance?", "en")
    assert "can't dance right now" in out["reply"] and "Robot Show is off" in out["reply"]
    out = sr.Router(llm_says({"skill": "gesture", "target": "high_five"}), a).handle("give me five", "en")
    assert out["reply"] == "Sure!" and ("gesture", "high_five") in a.calls
    out = sr.Router(llm_says({"skill": "chat", "target": ""}), a).handle("who built you?", "en")
    assert out["handled"] is False


def test_model_error_means_chat():
    def broken(prompt, text):
        raise TimeoutError("model busy")
    out = sr.Router(broken, Actions()).handle("hello", "en")
    assert out["handled"] is False and "busy" in out["error"]
