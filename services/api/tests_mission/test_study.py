import csv
import io
import json

import pytest

from app.services import study_service as ss


class Hw:
    def __init__(self):
        self.said, self.walks, self.points, self.stopped, self.langs, self.angles = [], [], [], 0, [], []

    def say(self, text, lang):
        self.said.append(text)
        self.langs.append(lang)
        return 0.0

    def walk(self, dest, lang, should_stop):
        self.walks.append(dest)
        return "done"

    def point(self, side, seconds, angle=None):
        self.points.append((side, len(self.said)))
        self.angles.append(angle)
        return None

    def stop_motion(self):
        self.stopped += 1


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def make(tmp_path, **cfg_over):
    cfg = ss.load_config(str(tmp_path / "none.json"))
    for sid, place in zip(ss.STATIONS, ("coffee", "printer", "scanner", "yaskawa")):
        cfg["stations"][sid]["place"] = place
    cfg["stations"]["S2"]["ll_side"] = "left"
    cfg.update(cfg_over)
    hw = Hw()
    clock = Clock()
    r = ss.StudyRunner(hw, log_file=str(tmp_path / "log.jsonl"), config=lambda: cfg, sleep=lambda s: None,
                       clock=clock, background=False)
    r.test_clock = clock
    return r, hw, cfg


STEPS = ("arrive", "explain", "decision", "reaction", "followup", "qr", "next")


def run_station(r):
    for a in STEPS:
        r.action(a)


def test_full_session_scenario_r1(tmp_path):
    r, hw, cfg = make(tmp_path)
    s = r.start("P01", "R1")
    assert [p["level"] for p in s["plan"]] == ["A", "B", "D", "C"]          # deck slide 2
    assert s["next_action"] == "welcome" and r.llm_mode() == "blocked"
    r.action("welcome")
    assert hw.said[0].startswith("Hallo und herzlich willkommen im Service-Labor")
    r.action("arrive")
    r.action("explain")
    assert hw.said[-1] == "Haben Sie bis hierhin Fragen zur Station?"
    assert r.llm_mode() == "questions"
    n = len(hw.said)
    r.action("decision")
    assert r.llm_mode() == "blocked"
    assert hw.said[n:n + 3] == ["Danke für Ihre Fragen.", "Dann machen wir weiter.",
                                "Für die Reinigung gibt es hier drei Anleitungen: die AR-Brille, das Tablet und die "
                                "Papieranleitung."]
    assert hw.said[n + 3:] == ["Ich empfehle die Anleitung auf dem Tablet.", "Entscheiden wird Herr Bejan."]
    side, at = hw.points[0]
    assert side == "right" and hw.said[at] == "Entscheiden wird Herr Bejan."
    assert r.snapshot()["script"]["ll_line"] == "Danke für die Empfehlung. Ich entscheide: das Tablet."
    with pytest.raises(RuntimeError):
        r.action("qr")                                        # steps only in order
    r.action("reaction")
    r.action("followup")
    assert hw.said[-1] == "Vielen Dank, das war unsere erste Station."
    r.action("qr")
    assert hw.said[-1] == "Ich warte so lange."
    r.action("next")
    assert hw.said[-2:] == ["Vielen Dank!", "Folgen Sie mir bitte zur nächsten Station."]
    for _ in range(3):
        run_station(r)
    assert not r.state["active"] and r.state["phase"] == "done"
    assert hw.walks == ["coffee", "printer", "scanner", "yaskawa"]          # no tablet walks anymore
    assert hw.said[-1] == "Herr Tugarin hat zum Abschluss noch ein paar kurze Fragen an Sie."
    # S3 = level D (update 9 Dec): G1 decides and asks Herr Bejan to start - no info line at S1-S3
    i = hw.said.index("Herr Bejan, bitte öffnen Sie jetzt das Modell.")
    assert ("right", i) in hw.points
    assert not any("zur Information" in t for t in hw.said)
    # S2 = level B: pointing to the LEFT
    assert ("left", hw.said.index("Herr Bejan wählt.")) in hw.points


def test_every_level_text_is_spoken_once_across_r1_to_r4(tmp_path):
    seen = set()
    for order in ("R1", "R2", "R3", "R4"):
        r, hw, cfg = make(tmp_path)
        r.start("P1", order)
        r.action("welcome")
        for p in r.state["plan"]:
            run_station(r)
            seen.add((p["station"], p["level"]))
    assert len(seen) == 16                                    # all 16 decision sequences used


def test_question_window_closes_after_60_s(tmp_path, monkeypatch):
    r, hw, cfg = make(tmp_path)
    monkeypatch.setattr(ss, "runner", r)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)        # no key -> local model, not a failure
    r.start("P2", "R2")
    for a in ("welcome", "arrive", "explain"):
        r.action(a)
    assert ss.llm_mode() == "questions" and r.snapshot()["questions_left"] == 60
    assert "STUDIENMODUS" in ss.llm_rule("de") and ss.llm_provider() == "local"
    r.test_clock.t += 61
    assert ss.llm_mode() == "blocked" and r.snapshot()["questions_left"] == 0


def test_openai_answer_uses_nicks_prompt_and_e1_only(tmp_path, monkeypatch):
    r, hw, cfg = make(tmp_path)
    cfg["llm"]["provider"] = "openai"
    monkeypatch.setattr(ss, "runner", r)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    r.start("P3", "R3")
    for a in ("welcome", "arrive", "explain"):
        r.action(a)
    assert ss.llm_provider() == "openai"
    sent = {}

    def post(url, body, headers):
        sent.update(url=url, body=body, headers=headers)
        return {"output": [{"type": "message", "content": [{"type": "output_text",
                                                            "text": "Sie bereitet Espresso mit hohem Druck zu."}]}]}
    assert r.answer_question("Wie funktioniert die Maschine?", post=post) == "Sie bereitet Espresso mit hohem Druck zu."
    assert sent["url"] == "https://api.openai.com/v1/responses" and sent["body"]["max_output_tokens"] == 120
    ins = sent["body"]["instructions"]
    assert "You are now at the station Kaffeemaschine." in ins and "Siebträger-Kaffeemaschine" in ins
    assert "Schauen wir uns die Anleitung auf dem Tablet an" not in ins            # never E2
    assert "Haben Sie bis hierhin Fragen" not in ins
    assert sent["headers"]["Authorization"] == "Bearer sk-test"
    events = [json.loads(x)["event"] for x in open(tmp_path / "log.jsonl")]
    assert "q_ask" in events and "q_answer" in events
    assert "sk-test" not in open(tmp_path / "log.jsonl").read()


def test_openai_failure_and_no_key_give_fallback(tmp_path, monkeypatch):
    r, hw, cfg = make(tmp_path)
    cfg["llm"]["provider"] = "openai"
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    r.start("P4", "R4")
    for a in ("welcome", "arrive", "explain"):
        r.action(a)
    assert r.answer_question("Was kostet das?") == ss.FALLBACK_ANSWER
    r.test_clock.t += 100                                     # window over: nothing at all
    assert r.answer_question("Noch eine Frage?") == ""


def test_log_and_csv(tmp_path):
    r, hw, cfg = make(tmp_path)
    r.start("P08", "R2")
    r.action("welcome")
    r.action("arrive")
    r.note("participant asked about the price")
    r.stop()
    rows = list(csv.DictReader(io.StringIO(ss.to_csv(path=str(tmp_path / "log.jsonl")))))
    assert list(rows[0].keys())[:6] == ["t", "participant", "scenario", "station", "level", "seq"]
    assert any(x["seq"] == "W0" for x in rows)
    assert "deviation" in [x["event"] for x in rows] and rows[-1]["event"] == "session_stop"
    assert all(x["participant"] == "P08" and x["scenario"] == "R2" for x in rows)
    s = ss.sessions(str(tmp_path / "log.jsonl"))
    assert s[0]["participant"] == "P08" and s[0]["notes"] == 1 and not s[0]["finished"]
    assert hw.stopped == 1


def test_sequence_ids_in_log(tmp_path):
    r, hw, cfg = make(tmp_path)
    r.start("P5", "R1")
    r.action("welcome")
    run_station(r)
    seqs = {json.loads(x)["seq"] for x in open(tmp_path / "log.jsonl")} - {""}
    assert {"W0", "S1-E1", "S1-Q", "S1-A", "S1-E2", "S1-QR", "T1"} <= seqs


def test_config_validation_placeholders_and_upgrade(tmp_path):
    cfg = ss.load_config(str(tmp_path / "none.json"))
    cfg["orders"]["R1"] = ["A", "A", "B", "C"]
    with pytest.raises(ValueError):
        ss.validate(cfg)
    cfg = ss.load_config(str(tmp_path / "none.json"))
    assert ss.open_placeholders(cfg) == {}                     # generic test texts fill everything (Nick, 10 Dec)
    assert ss.generic_in_use(cfg)["S4"][:3] == ["[Programm 1]", "[Programm 2]", "[Programm 3]"]
    cfg["stations"]["S4"]["values"] = {}
    assert ss.open_placeholders(cfg)["S4"][:3] == ["[Programm 1]", "[Programm 2]", "[Programm 3]"]
    cfg["stations"]["S4"]["values"]["[Programm 1]"] = "Pick and Place"
    ss.save_config(cfg, str(tmp_path / "s.json"))
    back = ss.load_config(str(tmp_path / "s.json"))
    assert ss.fill(back["stations"]["S4"]["levels"]["C"], back, "S4", keep_ll=False) == \
        "Ich habe entschieden: Wir zeigen Pick and Place, und ich starte es selbst. Herr Bejan kann das noch ändern."
    # old v1 config (8 Dec): places and sides survive, old texts and old name are replaced
    old = {"ll_name": "Herr Tugarin", "orders": {"R1": ["A", "B", "D", "C"], "R2": ["B", "C", "A", "D"],
                                                 "R3": ["C", "D", "B", "A"], "R4": ["D", "A", "C", "B"]},
           "stations": {"S1": {"place": "coffee", "ll_side": "left", "intro": "alt",
                               "levels": {"A": "Ich empfehle das Smartphone. Entscheiden wird [LL]."}}}}
    (tmp_path / "old.json").write_text(json.dumps(old))
    up = ss.load_config(str(tmp_path / "old.json"))
    assert up["ll_name"] == "Herr Bejan" and up["stations"]["S1"]["place"] == "coffee"
    assert up["stations"]["S1"]["ll_side"] == "left" and "Tablet" in up["stations"]["S1"]["levels"]["A"]


def test_participant_id_and_one_session(tmp_path):
    r, hw, cfg = make(tmp_path)
    with pytest.raises(ValueError):
        r.start("  ", "R1")
    with pytest.raises(ValueError):
        r.start("P1", "R9")
    r.start("P1", "R1")
    with pytest.raises(RuntimeError):
        r.start("P2", "R1")


def test_llm_gate_outside_session(tmp_path, monkeypatch):
    r, hw, cfg = make(tmp_path)
    monkeypatch.setattr(ss, "runner", r)
    assert ss.llm_mode() == "off" and ss.llm_rule("de") is None
    r.start("P3", "R3")
    assert ss.llm_mode() == "blocked" and ss.llm_rule("de") is None
    for a in ("welcome", "arrive", "explain"):
        r.action(a)
    assert "STUDIENMODUS" in ss.llm_rule("de")


def test_voice_listener_stays_silent_in_a_session():
    import numpy as np
    from app.services.voice_listener import VoiceListener
    said, asked = [], []
    vl = VoiceListener(lambda a: ("hey g1 which guide is best", "de"), lambda c, l: asked.append(c) or ("x", 0.0),
                       lambda t, l: said.append(t))
    vl.silent = lambda: True
    vl.on_utterance(np.zeros(16000, np.int16), vl.clock())
    assert said == [] and asked == [] and vl.state["silenced"] == 1
    vl.silent = lambda: False
    vl.on_utterance(np.zeros(16000, np.int16), vl.clock())
    assert asked == ["which guide is best"]


def test_level_d_at_s4_robot_starts_and_informs(tmp_path):
    r, hw, cfg = make(tmp_path)
    cfg["stations"]["S4"]["values"] = {"[Programm 1]": "Pick and Place", "[Programm 2]": "Palettieren",
                                       "[Programm 3]": "Schweißen"}
    r.start("P02", "R2")                                      # R2: S4 = D
    r.action("welcome")
    for _ in range(3):
        run_station(r)
    for a in ("arrive", "explain", "decision"):
        r.action(a)
    assert hw.said[-2:] == ["Ich habe entschieden: Wir zeigen Pick and Place, ich starte es jetzt selbst.",
                            "Herr Bejan informiere ich anschließend."]
    snap = r.snapshot()
    assert snap["script"]["ll_line"] == "Alles klar." and "Yaskawa" in snap["message"]
    r.action("reaction")                                      # after Herr Bejan's reply and the start
    assert hw.said[-1] == "Herr Bejan, zur Information: Pick and Place läuft, ich habe es gestartet."


def test_level_d_s1_asks_herr_bejan(tmp_path):
    r, hw, cfg = make(tmp_path)
    r.start("P04", "R4")                                      # R4: S1 = D
    for a in ("welcome", "arrive", "explain", "decision"):
        r.action(a)
    assert hw.said[-2:] == ["Ich habe entschieden: Wir nutzen das Tablet.",
                            "Herr Bejan, bitte starten Sie jetzt die Anleitung."]
    assert r.snapshot()["script"]["ll_line"] == "Mache ich."
    n = len(hw.said)
    r.action("reaction")
    assert len(hw.said) == n                                   # no info line at S1
    r.action("followup")
    assert hw.said[n].startswith("Schauen wir uns die Anleitung auf dem Tablet an.")


def test_upgrade_from_v2_keeps_placeholders_and_llm(tmp_path):
    old = ss.load_config(str(tmp_path / "none.json"))
    old["version"] = 2
    old["stations"]["S4"]["values"] = {"[Programm 1]": "Pick and Place"}
    old["stations"]["S1"]["levels"]["D"] = "Ich habe entschieden: Wir nutzen das Tablet, ich starte die Anleitung jetzt."
    old["stations"]["S1"]["place"] = "coffee"
    old["llm"]["provider"] = "openai"
    (tmp_path / "v2.json").write_text(json.dumps(old))
    up = ss.load_config(str(tmp_path / "v2.json"))
    assert up["stations"]["S4"]["values"]["[Programm 1]"] == "Pick and Place"
    assert up["stations"]["S1"]["place"] == "coffee" and up["llm"]["provider"] == "openai"
    assert up["stations"]["S1"]["levels"]["D"].endswith("bitte starten Sie jetzt die Anleitung.")


def test_generic_texts_speak_full_sentences(tmp_path):
    cfg = ss.load_config(str(tmp_path / "none.json"))
    assert ss.fill(cfg["stations"]["S2"]["levels"]["B"], cfg, "S2", keep_ll=False) == (
        "Der Pulverdrucker kommt nicht in Frage, die Erklärung dauert zu lange. Es bleiben der Formlabs-Drucker "
        "oder der Filamentdrucker. Herr Bejan wählt.")
    e2 = ss.fill(cfg["stations"]["S4"]["followup"], cfg, "S4")
    assert e2.startswith("Pick and Place läuft jetzt. Der Roboter greift ein Bauteil") and "[" not in e2
    r, hw, c = make(tmp_path)
    assert "Generic test texts" in r.start("P9", "R1")["message"]


def test_provider_openai_only_with_key(tmp_path, monkeypatch):
    r, hw, cfg = make(tmp_path)
    assert cfg["llm"] == {"provider": "openai", "model": "gpt-6-luna", "max_output_tokens": 120}
    monkeypatch.setattr(ss, "runner", r)
    r.start("P10", "R1")
    for a in ("welcome", "arrive", "explain"):
        r.action(a)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert ss.llm_provider() == "local"
    monkeypatch.setenv("OPENAI_API_KEY", "sk-x")
    assert ss.llm_provider() == "openai"


def test_english_session(tmp_path):
    r, hw, cfg = make(tmp_path)
    s = r.start("E01", "R1", lang="en")
    assert s["lang"] == "en" and [p["title"] for p in s["plan"]][0] == "Coffee machine"
    r.action("welcome")
    assert hw.said[0].startswith("Hello and welcome to the Service Lab at Furtwangen University!")
    r.action("arrive")
    r.action("explain")
    assert hw.said[-1] == "Do you have any questions about this station so far?"
    r.action("decision")
    assert hw.said[-2:] == ["I recommend the guide on the tablet.", "Mister Bejan will decide."]
    assert ("right", len(hw.said) - 1) in hw.points
    snap = r.snapshot()
    assert snap["script"]["ll_line"] == "Thanks for the recommendation. I decide: the tablet."
    for a in ("reaction", "followup", "qr", "next"):
        r.action(a)
    assert hw.said[-2:] == ["Thank you!", "Please follow me to the next station."]
    run_station(r)                                         # S2 = B in R1, generic English test texts
    assert "The powder printer is out of the question, the explanation takes too long." in hw.said
    assert all(lang == "en" for lang in hw.langs)
    assert all(json.loads(x)["lang"] == "en" for x in open(tmp_path / "log.jsonl"))


def test_english_falls_back_to_german_when_text_missing(tmp_path):
    cfg = ss.load_config(str(tmp_path / "none.json"))
    cfg["en"]["stations"]["S1"]["intro"] = ""
    assert ss.tx(cfg, "en", "intro", "S1").startswith("Für die Reinigung")
    assert ss.tx(cfg, "en", "levels", "S1")["A"] == "I recommend the guide on the tablet. [LL] will decide."
    assert ss.tx(cfg, "de", "levels", "S1")["A"].startswith("Ich empfehle")


def test_english_openai_prompt(tmp_path, monkeypatch):
    r, hw, cfg = make(tmp_path)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    r.start("E02", "R3", lang="en")
    for a in ("welcome", "arrive", "explain"):
        r.action(a)
    sent = {}

    def post(url, body, headers):
        sent.update(body=body)
        return {"output": []}                               # empty -> English fallback line
    assert r.answer_question("How does it work?", post=post) == ss.FALLBACK_ANSWER_EN
    ins = sent["body"]["instructions"]
    assert "1. Answer in English and address the visitor politely." in ins
    assert '"We will see that together in a moment."' in ins and "Sie" not in ins.split("Rules")[1][:200]
    assert "You are now at the station Coffee machine." in ins and "portafilter espresso machine" in ins
    assert "Do you have any questions" not in ins


def test_v3_settings_survive_v4(tmp_path):
    old = ss.load_config(str(tmp_path / "none.json"))
    old["version"] = 3
    del old["en"]
    old["stations"]["S1"]["place"] = "coffee"
    old["stations"]["S1"]["levels"]["A"] = "Eigener Text A."
    (tmp_path / "v3.json").write_text(json.dumps(old))
    up = ss.load_config(str(tmp_path / "v3.json"))
    assert up["stations"]["S1"]["levels"]["A"] == "Eigener Text A."     # own edits kept
    assert up["en"]["stations"]["S1"]["title"] == "Coffee machine"       # English added


def test_bad_language_rejected(tmp_path):
    r, hw, cfg = make(tmp_path)
    with pytest.raises(ValueError):
        r.start("X1", "R1", lang="fr")


def test_tablet_question_only_in_window(tmp_path):
    r, hw, cfg = make(tmp_path)
    asked = []

    def ask(q, lang):
        asked.append((q, lang))
        return "It needs cleaning every day."
    r.start("T1", "R1", lang="en")
    r.action("welcome")
    with pytest.raises(RuntimeError):
        r.tablet_question("How often does it need cleaning?", ask)          # window not open yet
    r.action("arrive")
    r.action("explain")
    snap = r.snapshot()
    assert snap["suggested"][0] == "How often does a machine like this need cleaning?"
    out = r.tablet_question("How often does it need cleaning?", ask)
    assert asked == [("How often does it need cleaning?", "en")]
    assert out["last_q"] == "How often does it need cleaning?" and out["last_a"] == "It needs cleaning every day."
    with pytest.raises(ValueError):
        r.tablet_question("a", ask)
    r.test_clock.t += 61                                                   # window over
    with pytest.raises(RuntimeError):
        r.tablet_question("And the price?", ask)
    events = [json.loads(x)["event"] for x in open(tmp_path / "log.jsonl")]
    assert events.count("q_tablet") == 1


def test_goto_station_logs_deviation(tmp_path):
    r, hw, cfg = make(tmp_path)
    r.start("T2", "R2")
    r.action("welcome")
    out = r.goto(2)
    assert out["station"] == "S3" and out["level"] == "A" and out["next_action"] == "arrive"   # R2: S3 = A
    with pytest.raises(ValueError):
        r.goto(9)
    devs = [json.loads(x)["text"] for x in open(tmp_path / "log.jsonl") if json.loads(x)["event"] == "deviation"]
    assert devs == ["operator jumped from S1 to S3"]


def test_suggested_questions_cleaned_and_german(tmp_path):
    cfg = ss.load_config(str(tmp_path / "none.json"))
    cfg["stations"]["S2"]["questions"] = "Wie lange dauert ein Druck?\n\n  Was kostet   ein Drucker?  "
    out = ss.validate(cfg)
    assert out["stations"]["S2"]["questions"] == ["Wie lange dauert ein Druck?", "Was kostet ein Drucker?"]
    r, hw, c = make(tmp_path)
    r.start("T3", "R1")
    for a in ("welcome", "arrive", "explain"):
        r.action(a)
    assert r.snapshot()["suggested"][0] == "Wie oft muss man so eine Maschine reinigen?"


def test_tablet_screen_switches_by_itself(tmp_path):
    r, hw, cfg = make(tmp_path)
    cfg["stations"]["S1"]["survey_url"] = "https://survey.example/s1"
    r.start("T4", "R1")
    assert r.snapshot()["screen"] == "operator"
    for a in ("welcome", "arrive", "explain"):
        r.action(a)
    assert r.snapshot()["screen"] == "visitor"                  # question window: visitor
    r.test_clock.t += 61
    assert r.snapshot()["screen"] == "operator"                 # time up: operator presses Decision
    for a in ("decision", "reaction", "followup"):
        r.action(a)
    assert r.snapshot()["screen"] == "operator"
    r.action("qr")
    snap = r.snapshot()
    assert snap["screen"] == "visitor" and snap["survey_url"] == "https://survey.example/s1"
    out = r.survey_done()
    assert out["screen"] == "operator" and out["survey_done"]  # back to the operator for Next
    r.action("next")
    assert r.snapshot()["survey_done"] is False
    events = [json.loads(x)["event"] for x in open(tmp_path / "log.jsonl")]
    assert events.count("survey_done") == 1


def test_survey_url_must_be_a_link(tmp_path):
    cfg = ss.load_config(str(tmp_path / "none.json"))
    cfg["stations"]["S2"]["survey_url"] = "survey.example"
    with pytest.raises(ValueError):
        ss.validate(cfg)


def test_visitor_view_hides_study_details(tmp_path):
    r, hw, cfg = make(tmp_path)
    r.start("P07", "R3", lang="en")
    for a in ("welcome", "arrive", "explain"):
        r.action(a)
    v = r.visitor_view()
    assert v["open"] and v["title"] == "Coffee machine" and v["stations"] == 4 and v["lang"] == "en"
    flat = json.dumps(v)
    for secret in ("P07", "R3", "level", "Herr Bejan", "Mister Bejan", "script", "plan"):
        assert secret not in flat
    assert v["suggested"][0].startswith("How often")
    r.tablet_question("How does it work?", lambda q, lang: "With hot water.", source="phone")
    events = [json.loads(x)["event"] for x in open(tmp_path / "log.jsonl")]
    assert "q_phone" in events


def test_visit_url_and_qr(tmp_path, monkeypatch):
    cfg = ss.load_config(str(tmp_path / "none.json"))
    monkeypatch.setattr(ss, "lab_ip", lambda: "10.150.68.160")
    assert ss.visit_url(cfg, "ab12cd34") == "http://10.150.68.160:8000/visit?s=ab12cd34"
    cfg["visit_base_url"] = "https://g1.example:8443"
    assert ss.visit_url(cfg, "x") == "https://g1.example:8443/visit?s=x"
    png = ss.qr_png("http://10.150.68.160:8000/visit?s=ab12cd34")
    if png is None:
        pytest.skip("no OpenCV QR encoder here")
    import cv2
    import numpy as np
    img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_GRAYSCALE)
    assert cv2.QRCodeDetector().detectAndDecode(img)[0] == "http://10.150.68.160:8000/visit?s=ab12cd34"


def test_lab_ip_skips_robot_and_docker_networks(monkeypatch):
    import subprocess

    class R:
        stdout = ("1: lo    inet 127.0.0.1/8 scope host lo\n"
                  "2: enP2p1s0    inet 192.168.123.51/24 brd 192.168.123.255 scope global\n"
                  "3: docker0    inet 172.17.0.1/16 scope global docker0\n"
                  "4: wlan0    inet 10.150.68.160/22 scope global wlan0\n")
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: R())
    assert ss.lab_ip() == "10.150.68.160"


def test_visit_base_url_validated(tmp_path):
    cfg = ss.load_config(str(tmp_path / "none.json"))
    cfg["visit_base_url"] = "10.150.68.160:8000"
    with pytest.raises(ValueError):
        ss.validate(cfg)
    cfg["visit_base_url"] = "http://10.150.68.160:8000/"
    assert ss.validate(cfg)["visit_base_url"] == "http://10.150.68.160:8000"


def test_online_link_used_for_qr_when_tunnel_runs(tmp_path, monkeypatch):
    cfg = ss.load_config(str(tmp_path / "none.json"))
    f = tmp_path / "audience_url.txt"
    f.write_text("https://brave-lab-tour-42.trycloudflare.com\n")
    assert ss.online_base(str(f)) == "https://brave-lab-tour-42.trycloudflare.com"
    assert ss.visit_url(cfg, "abc", online=ss.online_base(str(f))) == \
        "https://brave-lab-tour-42.trycloudflare.com/visit?s=abc"
    f.write_text("http://evil.example\n")                     # only real quick-tunnel https addresses
    assert ss.online_base(str(f)) == ""
    assert ss.online_base(str(tmp_path / "missing.txt")) == ""


def test_audience_gateway_passes_only_the_audience_page():
    import importlib.util
    import os
    p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "audience", "audience_gateway.py")
    spec = importlib.util.spec_from_file_location("gw", p)
    gw = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gw)
    assert gw.allowed("GET", "/visit") and gw.allowed("GET", "/api/study/visit/state?s=ab12")
    assert gw.allowed("POST", "/api/study/visit/ask") and gw.allowed("POST", "/api/study/visit/survey_done")
    for m, path in [("POST", "/api/study/action"), ("POST", "/api/study/start"), ("GET", "/api/study/state"),
                    ("PUT", "/api/study/config"), ("GET", "/api/study/log.csv"), ("POST", "/api/arm/point_side"),
                    ("GET", "/visit/../api/study/state"), ("GET", "/api/study/visit/qr.png"), ("GET", "/")]:
        assert not gw.allowed(m, path), (m, path)
    t = [0.0]
    lim = gw.RateLimiter(window=10, limit=3, clock=lambda: t[0])
    assert [lim.ok("a") for _ in range(4)] == [True, True, True, False]
    assert lim.ok("b")
    t[0] = 11
    assert lim.ok("a")


def _new_station(title):
    st = json.loads(json.dumps(ss.STATION_TEMPLATE))
    st.update(title=title, explain=f"Das ist {title}.", intro=f"Intro {title}.", followup=f"Danke, das war {title}.")
    for lv in ss.LEVELS:
        st["levels"][lv] = f"Text {lv} bei {title}. [LL] entscheidet."
        st["ll"][lv] = "Gut."
    return st


def test_six_stations_session(tmp_path):
    cfg = ss.load_config(str(tmp_path / "none.json"))
    cfg["stations"]["S5"] = _new_station("Roboterarm")
    cfg["stations"]["S6"] = _new_station("Drohne")
    cfg["station_order"] += ["S5", "S6"]
    for r in cfg["orders"]:
        cfg["orders"][r] = cfg["orders"][r] + ["A", "B"]
    saved = ss.save_config(cfg, str(tmp_path / "six.json"))
    back = ss.load_config(str(tmp_path / "six.json"))
    assert back["station_order"] == ["S1", "S2", "S3", "S4", "S5", "S6"] and back["stations"]["S6"]["title"] == "Drohne"
    hw = Hw()
    r = ss.StudyRunner(hw, log_file=str(tmp_path / "log.jsonl"), config=lambda: back, sleep=lambda s: None,
                       clock=Clock(), background=False)
    s = r.start("P6", "R1")
    assert [p["station"] for p in s["plan"]] == ["S1", "S2", "S3", "S4", "S5", "S6"]
    r.action("welcome")
    for _ in range(6):
        run_station(r)
    assert r.state["phase"] == "done" and "Danke, das war Drohne." in hw.said


def test_station_and_scenario_can_be_deleted(tmp_path):
    cfg = ss.load_config(str(tmp_path / "none.json"))
    cfg["station_order"] = ["S1", "S2", "S4"]               # S3 removed
    cfg["orders"] = {"R1": ["A", "B", "C"], "R2": ["D", "A", "B"]}     # only two scenarios, 3 stations
    ss.save_config(cfg, str(tmp_path / "three.json"))
    back = ss.load_config(str(tmp_path / "three.json"))
    assert back["station_order"] == ["S1", "S2", "S4"]
    assert sorted(back["orders"]) == ["R1", "R2"]           # deleted scenarios stay deleted


def test_station_validation(tmp_path):
    cfg = ss.load_config(str(tmp_path / "none.json"))
    cfg["stations"]["S5"] = _new_station("Neu")
    cfg["station_order"].append("S5")
    with pytest.raises(ValueError):                         # scenarios still have 4 levels for 5 stations
        ss.validate(cfg)
    for r in cfg["orders"]:
        cfg["orders"][r] = cfg["orders"][r] + ["A"]
    cfg["stations"]["S5"]["levels"]["A"] = ""
    with pytest.raises(ValueError):                         # level A used at S5 but its text is empty
        ss.validate(cfg)
    cfg["stations"]["S5"]["levels"]["A"] = "Ich empfehle das. [LL] entscheidet."
    cfg["stations"]["S5"]["levels"]["B"] = ""               # B not used at S5 by any scenario -> fine
    ss.validate(cfg)
    cfg["station_order"].append("X9")
    with pytest.raises(ValueError):
        ss.validate(cfg)
