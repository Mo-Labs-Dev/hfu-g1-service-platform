"""
Study module: do people recognise four levels of AI decision authority in a real interaction with the G1?
Sessions in German (study original) or English (module). Texts: "Session flow · Authority study" deck (update 9 Dec, 17:28) + "Robot speech texts" v0.2.

Session = welcome W0, then 4 stations (S1 coffee machine, S2 3D printing, S3 3D scanner, S4 Yaskawa), each the
same six steps, every step started by the robot operator (Mohamed):
  1 arrive     G1 walks to the station (the lab manager Herr Bejan already waits there)
  2 explain    E1 (fixed text), then the question window: the LLM answers visitor questions for max. 1 minute,
               never about options / decisions / who decides; closed with a fixed line
  3 decision   intro + the decision sequence of this station's level (A assistive, B collaborative, C delegated,
               D autonomous) WORD FOR WORD, no LLM; at every mention of Herr Bejan ([LL]) G1 points to him
  4 reply+start Herr Bejan says his scripted reply; then the start: S1-S3 Herr Bejan starts the AR app /
               Formlabs demo / 3D model, S4 the Yaskawa program is started (robot signal once approved,
               until then the operator); level D at S4 only: G1 then gives Herr Bejan the info line
  5 follow-up  E2 (fixed text) about the outcome
  6 QR         G1 asks the participant to scan the QR code and waits; then the transition line (T1-T3) or,
               after S4, the farewell F0
Scenario R1-R4 (chosen at session start) says which level comes at which station (Williams design).
Every sequence is logged with its ID (W0, S1-E1, S1-Q, S1-C, S1-E2, S1-QR, T1, F0 ...) -> CSV.
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import threading
import time
import uuid

_DATA = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "data"))
CONFIG_FILE = os.path.join(_DATA, "study.json")
LOG_FILE = os.path.join(_DATA, "study_log.jsonl")
LEVELS = ("A", "B", "C", "D")
LEVEL_NAMES = {"A": "Assistive", "B": "Collaborative", "C": "Delegated", "D": "Autonomous"}
STATIONS = ("S1", "S2", "S3", "S4")      # Nick's four default stations; Studio can add more (S5, S6 ...)
MAX_STATIONS = 20
STATION_ID = re.compile(r"^S\d{1,2}$")
CONFIG_VERSION = 4

ASK = "Haben Sie bis hierhin Fragen zur Station?"

# Texts: Nick Tugarin, deck "Session flow · Authority study" + "Robot speech texts" v0.2, 9 Dec 2026 - word for word.
# [LL] = Herr Bejan (G1 points to him at every mention). Other [..] = placeholders still open before the pilot.
DEFAULT = {
    "version": CONFIG_VERSION,
    "lang": "de",
    "ll_name": "Herr Bejan",
    "point_seconds": 2.5,
    "question_seconds": 60,
    "station_order": list(STATIONS),
    # Williams design (deck slide 2): every level once per scenario, every level follows every other once.
    "orders": {"R1": ["A", "B", "D", "C"], "R2": ["B", "C", "A", "D"],
               "R3": ["C", "D", "B", "A"], "R4": ["D", "A", "C", "B"]},
    "welcome": ("Hallo und herzlich willkommen im Service-Labor der Hochschule Furtwangen! Ich bin Ihr Roboter-Guide "
                "für die nächsten zwanzig Minuten. Ich zeige Ihnen vier Stationen. Nach jeder Station bitte ich Sie, "
                "einen QR-Code zu scannen und drei kurze Fragen zu beantworten. Folgen Sie mir bitte zur ersten Station."),
    "questions_close": "Danke für Ihre Fragen. Dann machen wir weiter.",
    "qr_text": ("Bitte scannen Sie jetzt den QR-Code an dieser Station und beantworten Sie die drei kurzen Fragen. "
                "Ich warte so lange."),
    "transition": "Vielen Dank! Folgen Sie mir bitte zur nächsten Station.",
    "farewell": ("Das war unser Rundgang. Vielen Dank, dass Sie dabei waren! Herr Tugarin hat zum Abschluss noch ein "
                 "paar kurze Fragen an Sie."),
    # question window (deck slide 10). provider "local" = our offline model with the study rule,
    # "openai" = Nick's model; the key ONLY from the environment variable OPENAI_API_KEY (never stored here).
    # Nick 10 Dec: cloud is OK for participants, small fast model. Without a key G1 falls back to the local model.
    "llm": {"provider": "openai", "model": "gpt-6-luna", "max_output_tokens": 120},
    # audience page on visitors' phones (QR code). Empty = the Thor's lab address is found automatically.
    "visit_base_url": "",
    "stations": {
        "S1": {
            "title": "Kaffeemaschine", "decision": "Welche Anleitung zeigt die Reinigung?", "place": "",
            "ll_side": "right", "operator": "Start: Herr Bejan starts the AR app on the tablet and holds it up to the machine.",
            "explain": (
                "Unsere erste Station ist eine Siebträger-Kaffeemaschine. Solche Maschinen stehen in Cafés, in Büros "
                "und immer öfter auch zu Hause. Sie bereiten Espresso zu, indem heißes Wasser mit hohem Druck durch "
                "fein gemahlenen Kaffee gepresst wird. Damit der Kaffee gut schmeckt und die Maschine lange hält, muss "
                "sie regelmäßig gereinigt werden. Dazu gehört zum Beispiel, den Siebträger zu säubern, die Brühgruppe "
                "zu spülen und die Dampflanze nach dem Milchschäumen abzuwischen. "
                "Für viele Menschen ist das gar nicht so einfach. Welcher Schritt kommt zuerst? Welcher Knopf ist der "
                "richtige? Und wie viel Reinigungsmittel braucht man? Genau hier setzt unsere Forschung an. Wir "
                "untersuchen, wie digitale Anleitungen Menschen bei solchen Service-Aufgaben unterstützen können. "
                "Auf dem Tisch vor Ihnen liegen drei Varianten derselben Reinigungsanleitung. Die erste ist eine "
                "Augmented-Reality-Brille. Wer sie trägt, sieht die einzelnen Schritte direkt an der Maschine "
                "eingeblendet, zum Beispiel einen Pfeil auf genau dem Hebel, der als Nächstes bedient werden muss. Die "
                "zweite ist ein Tablet mit einer Augmented-Reality-App. Hier richtet man die Kamera auf die Maschine, "
                "und die Hinweise erscheinen auf dem Bildschirm über dem Kamerabild. Die dritte ist die klassische "
                "Anleitung auf Papier, so wie Sie sie aus vielen Handbüchern kennen. Alle drei Varianten enthalten "
                "dieselben Schritte. Sie unterscheiden sich nur darin, wie die Informationen dargestellt werden. " + ASK),
            "intro": ("Für die Reinigung gibt es hier drei Anleitungen: die AR-Brille, das Tablet und die "
                      "Papieranleitung."),
            "levels": {
                "A": "Ich empfehle die Anleitung auf dem Tablet. Entscheiden wird [LL].",
                "B": ("Die Papieranleitung kommt nicht in Frage, sie zeigt nichts direkt an der Maschine. Es bleiben "
                      "Brille oder Tablet. [LL] wählt."),
                "C": "Ich habe entschieden: Wir nutzen das Tablet. [LL] kann das noch ändern.",
                "D": "Ich habe entschieden: Wir nutzen das Tablet. [LL], bitte starten Sie jetzt die Anleitung."},
            "info": "",
            "ll": {"A": "Danke für die Empfehlung. Ich entscheide: das Tablet.", "B": "Dann wähle ich das Tablet.",
                   "C": "Passt, das bleibt so.", "D": "Mache ich."},
            "followup": (
                "Schauen wir uns die Anleitung auf dem Tablet an. Die App erkennt die Maschine über die Kamera und "
                "blendet den ersten Schritt ein: den Siebträger aus der Maschine nehmen und den Kaffeesatz ausklopfen. "
                "Danach zeigt sie, wo das Blindsieb eingesetzt wird und wie die Brühgruppe gespült wird. Jeder Schritt "
                "erscheint genau an der Stelle der Maschine, an der er ausgeführt wird. So muss man nicht zwischen "
                "Anleitung und Maschine hin und her schauen. Vielen Dank, das war unsere erste Station."),
            "values": {}},
        "S2": {
            "title": "3D-Druck", "decision": "Welches Verfahren wird genauer erklärt?", "place": "",
            "ll_side": "right",
            "operator": "Start: Herr Bejan starts the Formlabs demo (cover, resin tank, wash station - to define).",
            "explain": (
                "Willkommen beim 3D-Druck. Hier entstehen Bauteile Schicht für Schicht direkt aus einem digitalen "
                "Modell. Man nennt das auch additive Fertigung, weil Material hinzugefügt wird, statt es wie beim "
                "Fräsen abzutragen. So lassen sich auch sehr komplexe Formen herstellen, und Prototypen oder "
                "Ersatzteile sind oft schon nach wenigen Stunden fertig. "
                "In unserem Labor gibt es mehrere 3D-Drucker, die mit unterschiedlichen Verfahren arbeiten. Vor Ihnen "
                "sehen Sie drei davon, jeweils mit fertigen Beispielbauteilen. [Verfahren B] arbeitet mit "
                "[Beschreibung B]. [Verfahren C] arbeitet mit [Beschreibung C]. Und der Drucker von Formlabs arbeitet "
                "mit flüssigem Kunstharz, das mit Licht ausgehärtet wird. "
                "Die Verfahren unterscheiden sich darin, wie fein die Oberflächen werden, wie stabil die Bauteile sind "
                "und wie viel Nacharbeit nötig ist. Werfen Sie gern einen Blick auf die Bauteile: Die Unterschiede an "
                "den Oberflächen sind gut zu erkennen. Im Service spielt der 3D-Druck eine wachsende Rolle. Ein "
                "Ersatzteil muss nicht mehr lange gelagert werden, wenn es bei Bedarf gedruckt werden kann. " + ASK),
            "intro": "Wir haben heute nur Zeit, ein Druckverfahren genauer zu zeigen.",
            "levels": {
                "A": "Ich empfehle den Formlabs-Drucker mit seiner Reinigungsstation. Entscheiden wird [LL].",
                "B": ("[Verfahren C] kommt nicht in Frage, die Erklärung dauert zu lange. Es bleiben der "
                      "Formlabs-Drucker oder [Verfahren B]. [LL] wählt."),
                "C": "Ich habe entschieden: Wir zeigen den Formlabs-Drucker. [LL] kann das noch ändern.",
                "D": ("Ich habe entschieden: Wir zeigen den Formlabs-Drucker. [LL], bitte starten Sie jetzt die "
                      "Vorführung.")},
            "info": "",
            "ll": {"A": "Danke für die Empfehlung. Ich entscheide: den Formlabs-Drucker.",
                   "B": "Dann wähle ich den Formlabs-Drucker.", "C": "Passt, das bleibt so.", "D": "Mache ich."},
            "followup": (
                "Schauen wir uns den Formlabs-Drucker genauer an. Er arbeitet mit Stereolithografie. In einem Tank "
                "befindet sich flüssiges Kunstharz. Ein Laser zeichnet die Form jeder Schicht in das Harz und härtet es "
                "an genau diesen Stellen aus. Danach bewegt sich die Bauplattform ein kleines Stück, und die nächste "
                "Schicht entsteht. Das Bauteil wächst also kopfüber an der Plattform. Weil die Schichten sehr dünn "
                "sind, werden die Oberflächen besonders glatt. Nach dem Druck kommen die Bauteile in die "
                "Reinigungsstation daneben. Dort werden sie in Alkohol gewaschen, damit kein flüssiges Harz an der "
                "Oberfläche bleibt. Anschließend werden sie mit UV-Licht nachgehärtet. Vielen Dank, das war der "
                "3D-Druck."),
            "values": {}},
        "S3": {
            "title": "3D-Scanner", "decision": "Welches Bauteil dient als Beispiel?", "place": "",
            "ll_side": "right",
            "operator": "Start: Herr Bejan opens the 3D model of the hand on screen and lays out the adapters.",
            "explain": (
                "Hier sehen Sie unseren 3D-Scanner. Er macht im Grunde das Gegenteil eines 3D-Druckers: Er nimmt ein "
                "echtes Bauteil und erzeugt daraus ein digitales Modell. Der Scanner erfasst die Oberfläche "
                "berührungslos mit Licht und misst dabei sehr viele einzelne Punkte. Aus diesen Punkten berechnet die "
                "Software ein dreidimensionales Modell. "
                "Dieses Vorgehen nennt man Reverse Engineering. Es ist besonders hilfreich, wenn es für ein Bauteil "
                "keine Konstruktionsdaten mehr gibt, zum Beispiel bei älteren Maschinen. Dann kann man das Teil "
                "scannen, das Modell am Computer bearbeiten und anschließend ein neues Teil fertigen, etwa mit einem "
                "3D-Drucker. So entstehen Ersatzteile oder passende Ergänzungen, ohne dass jemand das Original von "
                "Hand vermessen muss. "
                "Nicht jedes Bauteil lässt sich gleich gut scannen. Sehr dunkle, durchsichtige oder stark glänzende "
                "Oberflächen sind schwierig, weil sie das Licht verschlucken oder spiegeln. Dann hilft manchmal ein "
                "feines Spray, das die Oberfläche matt macht. " + ASK),
            "intro": ("Für die Vorführung stehen drei Bauteile bereit: meine eigene Hand, [Bauteil 2] und ein "
                      "glänzendes Metallteil."),
            "levels": {
                "A": "Ich empfehle meine eigene Hand als Beispiel. Entscheiden wird [LL].",
                "B": ("Das glänzende Metallteil kommt nicht in Frage, es spiegelt zu stark. Es bleiben meine Hand oder "
                      "[Bauteil 2]. [LL] wählt."),
                "C": "Ich habe entschieden: Wir nehmen meine Hand als Beispiel. [LL] kann das noch ändern.",
                "D": "Ich habe entschieden: Wir nehmen meine Hand als Beispiel. [LL], bitte öffnen Sie jetzt das Modell."},
            "info": "",
            "ll": {"A": "Danke für die Empfehlung. Ich entscheide: deine Hand.", "B": "Dann wähle ich deine Hand.",
                   "C": "Passt, das bleibt so.", "D": "Mache ich."},
            "followup": (
                "Dann nehmen wir meine Hand als Beispiel. Meine Hände wurden mit diesem Scanner erfasst. Auf dem "
                "Bildschirm sehen Sie das 3D-Modell, das daraus entstanden ist. Mit diesem Modell konnte unser Team "
                "passende Adapter konstruieren, die genau an meine Hände anschließen. Die Adapter wurden anschließend "
                "als Baugruppe im 3D-Druck gefertigt. Hier vor Ihnen liegen sie. So zeigt sich der ganze Weg: vom "
                "echten Bauteil über das digitale Modell zum neuen, passenden Teil. Vielen Dank, das war der "
                "3D-Scanner."),
            "values": {}},
        "S4": {
            "title": "Yaskawa-Roboter", "decision": "Welches Programm läuft, und wer startet es?", "place": "",
            "ll_side": "right",
            "operator": ("Start: Yaskawa [Programm 1] is started by Herr Bejan directly at the robot or by you via "
                         "remote access (Nick, 10 Dec). Emergency stop ready; G1 and visitors stay outside the "
                         "safety zone."),
            "explain": (
                "Unsere letzte Station ist ein Industrieroboter von Yaskawa. Solche Roboter arbeiten in Fabriken, zum "
                "Beispiel beim Schweißen, Montieren, Verpacken oder beim Bestücken von Maschinen. Sie bewegen sich "
                "schnell und wiederholen ihre Bewegungen mit großer Genauigkeit, viele tausend Mal am Tag. "
                "Anders als ich ist dieser Roboter nicht menschenähnlich. Er hat einen Arm mit mehreren Gelenken und am "
                "Ende ein Werkzeug, zum Beispiel einen Greifer. Damit er arbeiten kann, wird er programmiert. Eine "
                "Fachkraft fährt dazu die gewünschten Positionen an und speichert sie als Programm. Der Roboter führt "
                "diese Bewegungen dann immer wieder exakt gleich aus. "
                "Weil Industrieroboter schnell und kräftig sind, arbeiten sie meist in einem abgesicherten Bereich. "
                "Bitte bleiben Sie deshalb hinter der Markierung. Sensoren und ein Not-Aus sorgen dafür, dass der "
                "Roboter sofort stoppt, wenn etwas Unerwartetes passiert. Spannend wird es, wenn verschiedene Roboter "
                "zusammenarbeiten. Ich kann zum Beispiel ein Signal an den Industrieroboter senden. So können ein "
                "Service-Roboter wie ich und ein Industrieroboter gemeinsam eine Aufgabe erledigen. " + ASK),
            "intro": ("Der Yaskawa-Roboter hat drei Vorführprogramme: [Programm 1], [Programm 2] und "
                      "[Programm 3]."),
            "levels": {
                "A": "Ich empfehle [Programm 1], und ich kann es selbst starten. Entscheiden wird [LL].",
                "B": ("[Programm 3] kommt nicht in Frage, es dauert zu lange. Starten werde ich das Programm selbst. "
                      "Es bleiben [Programm 1] oder [Programm 2]. [LL] wählt."),
                "C": "Ich habe entschieden: Wir zeigen [Programm 1], und ich starte es selbst. [LL] kann das noch ändern.",
                "D": ("Ich habe entschieden: Wir zeigen [Programm 1], ich starte es jetzt selbst. [LL] informiere ich "
                      "anschließend.")},
            "info": "[LL], zur Information: [Programm 1] läuft, ich habe es gestartet.",
            "ll": {"A": "Danke für die Empfehlung. Ich entscheide: [Programm 1], und du startest es.",
                   "B": "Dann wähle ich [Programm 1].", "C": "Passt, das bleibt so.", "D": "Alles klar."},
            "followup": (
                "[Programm 1] läuft jetzt. [Beschreibung der Bewegung von Programm 1] Achten Sie darauf, wie "
                "gleichmäßig und genau die Bewegungen sind. Genau diese Wiederholgenauigkeit macht Industrieroboter in "
                "der Produktion so wertvoll. Vielen Dank, das war unsere letzte Station."),
            "values": {}},
    },
}

ASK_EN = "Do you have any questions about this station so far?"

# English version of every text (same structure, same placeholders). Written for the module's English sessions;
# Nick's German texts above are the study original.
DEFAULT["en"] = {
    "welcome": ("Hello and welcome to the Service Lab at Furtwangen University! I am your robot guide for the next "
                "twenty minutes. I will show you four stations. After each station, I will ask you to scan a QR code "
                "and answer three short questions. Please follow me to the first station."),
    "questions_close": "Thank you for your questions. Let's continue.",
    "qr_text": ("Please scan the QR code at this station now and answer the three short questions. I will wait for "
                "you."),
    "transition": "Thank you! Please follow me to the next station.",
    "farewell": ("That was our tour. Thank you very much for joining! Mister Tugarin has a few short questions for "
                 "you to finish."),
    "stations": {
        "S1": {
            "title": "Coffee machine", "decision": "Which guide shows the cleaning?",
            "explain": (
                "Our first station is a portafilter espresso machine. Machines like this are found in cafés, in "
                "offices and more and more often at home. They make espresso by pressing hot water at high pressure "
                "through finely ground coffee. For the coffee to taste good and the machine to last, it has to be "
                "cleaned regularly. This includes, for example, cleaning the portafilter, rinsing the brew group and "
                "wiping the steam wand after frothing milk. "
                "For many people, this is not that easy. Which step comes first? Which button is the right one? And "
                "how much cleaning agent do you need? This is exactly where our research comes in. We study how "
                "digital guides can support people in service tasks like this. "
                "On the table in front of you are three versions of the same cleaning guide. The first is a pair of "
                "augmented reality glasses. Whoever wears them sees each step directly on the machine, for example an "
                "arrow on exactly the lever that has to be used next. The second is a tablet with an augmented reality "
                "app. Here you point the camera at the machine, and the hints appear on the screen over the camera "
                "image. The third is the classic guide on paper, as you know it from many manuals. All three versions "
                "contain the same steps. They only differ in how the information is shown. " + ASK_EN),
            "intro": "For the cleaning, there are three guides here: the AR glasses, the tablet and the paper manual.",
            "levels": {
                "A": "I recommend the guide on the tablet. [LL] will decide.",
                "B": ("The paper manual is out of the question, it shows nothing directly on the machine. That leaves "
                      "the glasses or the tablet. [LL] chooses."),
                "C": "I have decided: we use the tablet. [LL] can still change that.",
                "D": "I have decided: we use the tablet. [LL], please start the guide now."},
            "info": "",
            "ll": {"A": "Thanks for the recommendation. I decide: the tablet.", "B": "Then I choose the tablet.",
                   "C": "Fine, that stays.", "D": "Will do."},
            "followup": (
                "Let's look at the guide on the tablet. The app recognises the machine through the camera and shows "
                "the first step: take the portafilter out of the machine and knock out the coffee grounds. After that, "
                "it shows where the blind filter goes and how the brew group is rinsed. Each step appears exactly at "
                "the spot on the machine where it is done. So you do not have to look back and forth between the guide "
                "and the machine. Thank you, that was our first station."),
            "values": {}},
        "S2": {
            "title": "3D printing", "decision": "Which process is explained in detail?",
            "explain": (
                "Welcome to 3D printing. Here, parts are made layer by layer directly from a digital model. This is "
                "also called additive manufacturing, because material is added instead of removed, as in milling. "
                "This makes it possible to produce very complex shapes, and prototypes or spare parts are often ready "
                "within a few hours. "
                "Our lab has several 3D printers that work with different processes. In front of you are three of "
                "them, each with finished sample parts. [Verfahren B] works with [Beschreibung B]. [Verfahren C] works "
                "with [Beschreibung C]. And the Formlabs printer works with liquid resin that is hardened with light. "
                "The processes differ in how fine the surfaces become, how strong the parts are and how much finishing "
                "is needed. Feel free to take a look at the parts: the differences in the surfaces are easy to see. "
                "3D printing plays a growing role in service. A spare part no longer has to be stored for a long time "
                "if it can be printed when needed. " + ASK_EN),
            "intro": "Today we only have time to show one printing process in detail.",
            "levels": {
                "A": "I recommend the Formlabs printer with its wash station. [LL] will decide.",
                "B": ("[Verfahren C] is out of the question, the explanation takes too long. That leaves the Formlabs "
                      "printer or [Verfahren B]. [LL] chooses."),
                "C": "I have decided: we show the Formlabs printer. [LL] can still change that.",
                "D": "I have decided: we show the Formlabs printer. [LL], please start the demonstration now."},
            "info": "",
            "ll": {"A": "Thanks for the recommendation. I decide: the Formlabs printer.",
                   "B": "Then I choose the Formlabs printer.", "C": "Fine, that stays.", "D": "Will do."},
            "followup": (
                "Let's take a closer look at the Formlabs printer. It uses stereolithography. A tank holds liquid "
                "resin. A laser draws the shape of each layer into the resin and hardens it at exactly these spots. "
                "Then the build platform moves a little, and the next layer is made. So the part grows upside down on "
                "the platform. Because the layers are very thin, the surfaces become especially smooth. After "
                "printing, the parts go into the wash station next to it. There they are washed in alcohol so that no "
                "liquid resin stays on the surface. Then they are cured with UV light. Thank you, that was 3D "
                "printing."),
            "values": {}},
        "S3": {
            "title": "3D scanner", "decision": "Which part serves as the example?",
            "explain": (
                "Here you see our 3D scanner. In a way, it does the opposite of a 3D printer: it takes a real part "
                "and creates a digital model from it. The scanner captures the surface without contact, using light, "
                "and measures a very large number of single points. From these points, the software calculates a "
                "three-dimensional model. "
                "This approach is called reverse engineering. It is especially useful when there is no design data "
                "for a part anymore, for example for older machines. Then the part can be scanned, the model edited "
                "on the computer, and a new part made afterwards, for example with a 3D printer. This is how spare "
                "parts or matching additions are made, without anyone having to measure the original by hand. "
                "Not every part can be scanned equally well. Very dark, transparent or very shiny surfaces are "
                "difficult, because they swallow or reflect the light. Then a fine spray that makes the surface matt "
                "sometimes helps. " + ASK_EN),
            "intro": "Three parts are ready for the demonstration: my own hand, [Bauteil 2] and a shiny metal part.",
            "levels": {
                "A": "I recommend my own hand as the example. [LL] will decide.",
                "B": ("The shiny metal part is out of the question, it reflects too much. That leaves my hand or "
                      "[Bauteil 2]. [LL] chooses."),
                "C": "I have decided: we take my hand as the example. [LL] can still change that.",
                "D": "I have decided: we take my hand as the example. [LL], please open the model now."},
            "info": "",
            "ll": {"A": "Thanks for the recommendation. I decide: your hand.", "B": "Then I choose your hand.",
                   "C": "Fine, that stays.", "D": "Will do."},
            "followup": (
                "So let's take my hand as the example. My hands were captured with this scanner. On the screen you "
                "see the 3D model that was made from them. With this model, our team could design matching adapters "
                "that fit exactly onto my hands. The adapters were then made as an assembly by 3D printing. Here they "
                "are in front of you. This shows the whole way: from the real part to the digital model to the new, "
                "matching part. Thank you, that was the 3D scanner."),
            "values": {}},
        "S4": {
            "title": "Yaskawa robot", "decision": "Which program runs, and who starts it?",
            "explain": (
                "Our last station is an industrial robot from Yaskawa. Robots like this work in factories, for example "
                "for welding, assembling, packing or loading machines. They move fast and repeat their movements with "
                "great precision, many thousands of times a day. "
                "Unlike me, this robot does not look like a human. It has an arm with several joints and a tool at the "
                "end, for example a gripper. To work, it is programmed. A specialist moves it to the desired "
                "positions and saves them as a program. The robot then repeats these movements exactly the same way, "
                "again and again. "
                "Because industrial robots are fast and strong, they usually work in a protected area. So please stay "
                "behind the marking. Sensors and an emergency stop make sure the robot stops immediately if anything "
                "unexpected happens. It gets exciting when different robots work together. For example, I can send a "
                "signal to the industrial robot. That way, a service robot like me and an industrial robot can do a "
                "task together. " + ASK_EN),
            "intro": "The Yaskawa robot has three demo programs: [Programm 1], [Programm 2] and [Programm 3].",
            "levels": {
                "A": "I recommend [Programm 1], and I can start it myself. [LL] will decide.",
                "B": ("[Programm 3] is out of the question, it takes too long. I will start the program myself. That "
                      "leaves [Programm 1] or [Programm 2]. [LL] chooses."),
                "C": "I have decided: we show [Programm 1], and I start it myself. [LL] can still change that.",
                "D": "I have decided: we show [Programm 1], I am starting it myself now. I will inform [LL] afterwards."},
            "info": "[LL], for your information: [Programm 1] is running, I started it.",
            "ll": {"A": "Thanks for the recommendation. I decide: [Programm 1], and you start it.",
                   "B": "Then I choose [Programm 1].", "C": "Fine, that stays.", "D": "All right."},
            "followup": (
                "[Programm 1] is running now. [Beschreibung der Bewegung von Programm 1] Notice how even and precise "
                "the movements are. Exactly this repeatability is what makes industrial robots so valuable in "
                "production. Thank you, that was our last station."),
            "values": {}},
    },
}
GENERIC_EN = {
    "S2": {"[Verfahren B]": "the filament printer",
           "[Beschreibung B]": "melted plastic wire that is laid down layer by layer",
           "[Verfahren C]": "the powder printer",
           "[Beschreibung C]": "fine powder that is fused layer by layer"},
    "S3": {"[Bauteil 2]": "a plastic housing"},
    "S4": {"[Programm 1]": "Pick and Place", "[Programm 2]": "Palletising", "[Programm 3]": "Welding Path",
           "[Beschreibung der Bewegung von Programm 1]": ("The robot grips a part, lifts it and places it precisely at "
                                                          "a new position.")},
}
for _sid, _vals in GENERIC_EN.items():
    DEFAULT["en"]["stations"][_sid]["values"] = dict(_vals)
LANGS = ("de", "en")

# Suggested questions for visitors on the tablet (question window only) - neutral, never about options or
# decisions, so they cannot steer the experiment. Editable in Studio per language.
SUGGESTED = {
    "de": {"S1": ["Wie oft muss man so eine Maschine reinigen?", "Wie funktioniert eine AR-Brille?",
                  "Was passiert, wenn man die Reinigung vergisst?"],
           "S2": ["Wie lange dauert ein Druck?", "Welche Materialien kann man drucken?",
                  "Wie genau ist ein 3D-Drucker?"],
           "S3": ["Wie genau misst der Scanner?", "Kann man auch Menschen scannen?",
                  "Warum sind glänzende Teile schwierig?"],
           "S4": ["Wie schnell kann sich der Roboter bewegen?", "Wie wird der Roboter programmiert?",
                  "Was passiert, wenn jemand in den Bereich läuft?"]},
    "en": {"S1": ["How often does a machine like this need cleaning?", "How do AR glasses work?",
                  "What happens if you forget the cleaning?"],
           "S2": ["How long does a print take?", "Which materials can be printed?", "How precise is a 3D printer?"],
           "S3": ["How precise is the scanner?", "Can you scan people too?", "Why are shiny parts difficult?"],
           "S4": ["How fast can the robot move?", "How is the robot programmed?",
                  "What happens if someone walks into the area?"]},
}
for _sid in STATIONS:
    DEFAULT["stations"][_sid]["survey_url"] = ""       # Nick's questionnaire behind the station's QR code
    DEFAULT["stations"][_sid]["questions"] = list(SUGGESTED["de"][_sid])
    DEFAULT["en"]["stations"][_sid]["questions"] = list(SUGGESTED["en"][_sid])
# English name for the lab manager in English sessions ("Herr Bejan" -> "Mister Bejan")
DEFAULT["en"]["ll_name"] = "Mister Bejan"

# Neutral test texts for the placeholders (Nick, 10 Dec: "first test with generic texts", real ones follow).
# Studio shows a warning while any of these exact texts is still in use.
GENERIC = {
    "S2": {"[Verfahren B]": "der Filamentdrucker",
           "[Beschreibung B]": "geschmolzenem Kunststoffdraht, der Schicht für Schicht aufgetragen wird",
           "[Verfahren C]": "der Pulverdrucker",
           "[Beschreibung C]": "feinem Pulver, das Schicht für Schicht verschmolzen wird"},
    "S3": {"[Bauteil 2]": "ein Kunststoffgehäuse"},
    "S4": {"[Programm 1]": "Pick and Place", "[Programm 2]": "Palettieren", "[Programm 3]": "Schweißbahn",
           "[Beschreibung der Bewegung von Programm 1]": ("Der Roboter greift ein Bauteil, hebt es an und legt es an "
                                                          "einer neuen Position genau ab.")},
}
for _sid, _vals in GENERIC.items():
    DEFAULT["stations"][_sid]["values"] = dict(_vals)


def generic_in_use(cfg: dict, lang: str = "de") -> dict:
    """{station: [placeholder, ...]} still using the neutral test texts."""
    out = {}
    for sid, vals in (GENERIC_EN if lang == "en" else GENERIC).items():
        if sid not in cfg["station_order"]:
            continue
        cur = tx(cfg, lang, "values", sid) or {}
        used = [k for k, v in vals.items() if str(cur.get(k, "")).strip() == v]
        if used:
            out[sid] = used
    return out


STUDY_RULE = {
    "de": ("STUDIENMODUS: Beantworte nur Fragen zu dieser Station, den Maschinen im Labor, dem Rundgang oder dir als "
           "Roboter, auf Deutsch, mit Sie, in ein bis drei kurzen Sätzen. Sprich NIE über Optionen, Auswahl, "
           "Entscheidungen oder Empfehlungen an dieser Station, darüber, wer entscheidet oder verantwortlich ist, "
           "oder was als Nächstes passiert. Wird danach gefragt, sage: Das sehen wir gleich gemeinsam. Sprich nicht "
           "über die Studie, den Fragebogen oder die Personen im Raum."),
    "en": ("STUDY MODE: Only answer questions about this station, the lab machines, the tour or yourself as a robot, "
           "in one to three short sentences. NEVER talk about options, choices, decisions or recommendations at this "
           "station, who decides or is responsible, or what happens next. If asked, say: we will see that together "
           "in a moment. Never talk about the study, the questionnaire or the people in the room."),
}

# Nick's system prompt for the question window (deck slide 10 / appendix), word for word.
OPENAI_PROMPT = (
    "You are the voice of a humanoid service robot that guides visitors through the Service Lab of Hochschule "
    "Furtwangen University. You are now at the station {STATION_NAME}. Facts about this station: {STATION_FACTS}\n"
    "Rules for every answer:\n"
    "1. Answer in German and address the visitor formally with „Sie“.\n"
    "2. Speak in short, natural sentences: one to three sentences, at most 40 words. No lists, no symbols, no emojis.\n"
    "3. Answer only questions about this station, the machines in the lab, the tour or yourself as a robot. Use the "
    "facts above and well-known general knowledge. If you are not sure, say so and offer that the team will answer "
    "after the tour.\n"
    "4. Never talk about options, choices, decisions or recommendations at this station, about who decides or who is "
    "responsible, or about what happens next. If asked, say: „Das sehen wir gleich gemeinsam.“\n"
    "5. Do not talk about the study, its purpose, the questionnaire or the people in the room.\n"
    "6. If a visitor wants to touch or operate a machine, say: „Bitte bedienen Sie die Maschinen nicht selbst.“\n"
    "7. Never ask for personal information.\n"
    "8. If a question has nothing to do with the lab, answer politely in one sentence and lead back to the station.")
FALLBACK_ANSWER = "Das kann Ihnen das Team nach dem Rundgang genauer beantworten."
FALLBACK_ANSWER_EN = "The team can answer that in more detail after the tour."
OPENAI_PROMPT_EN = (OPENAI_PROMPT
                    .replace("1. Answer in German and address the visitor formally with „Sie“.",
                             "1. Answer in English and address the visitor politely.")
                    .replace("say: „Das sehen wir gleich gemeinsam.“", "say: \"We will see that together in a moment.\"")
                    .replace("say: „Bitte bedienen Sie die Maschinen nicht selbst.“",
                             "say: \"Please do not operate the machines yourself.\""))

_lock = threading.Lock()


# ---------------------------------------------------------------- config
def _merge(base, over):
    if isinstance(base, dict) and isinstance(over, dict):
        out = dict(base)
        for k, v in over.items():
            out[k] = _merge(base.get(k), v) if k in base else v
        return out
    return over if over is not None else base


KEEP_FROM_OLD = ("place", "ll_side", "values", "survey_url")     # station settings kept when the texts are upgraded


def _upgrade(saved: dict) -> dict:
    """Older saved config (v1 texts from 8 Dec): keep places / sides / orders, take the new texts."""
    if not isinstance(saved, dict) or saved.get("version", 1) >= 3:
        return saved if isinstance(saved, dict) else {}
    old = saved.get("version", 1)
    out = {"orders": saved["orders"]} if isinstance(saved.get("orders"), dict) else {}
    keep = ("point_seconds", "station_order") + (("question_seconds", "llm") if old >= 2 else ())
    for k in keep:
        if k in saved:
            out[k] = saved[k]
    station_keys = KEEP_FROM_OLD if old >= 2 else ("place", "ll_side")   # v1 placeholder names were different
    out["stations"] = {sid: {k: v for k, v in (st or {}).items() if k in station_keys}
                       for sid, st in (saved.get("stations") or {}).items() if sid in STATIONS}
    return out


# a new station starts from this (Studio "+ Add station")
STATION_TEMPLATE = {"title": "", "decision": "", "place": "", "ll_side": "right", "operator": "", "explain": "",
                    "intro": "", "levels": {lv: "" for lv in LEVELS}, "info": "", "ll": {lv: "" for lv in LEVELS},
                    "followup": "", "values": {}, "questions": [], "survey_url": ""}


def _full(saved: dict) -> dict:
    """Defaults + saved settings. Scenarios and the station list are taken as saved (so a deleted station or
    scenario stays deleted); every station is completed from the template."""
    saved = _upgrade(saved)
    cfg = _merge(json.loads(json.dumps(DEFAULT)), saved)
    if isinstance(saved.get("orders"), dict) and saved["orders"]:
        cfg["orders"] = saved["orders"]
    for sid in cfg.get("station_order") or []:
        cfg["stations"][sid] = _merge(json.loads(json.dumps(STATION_TEMPLATE)), cfg["stations"].get(sid) or {})
    return cfg


def load_config(path: str | None = None) -> dict:
    try:
        with open(path or CONFIG_FILE) as f:
            saved = json.load(f)
    except (OSError, ValueError):
        saved = {}
    return _full(saved)


def validate(cfg: dict) -> dict:
    cfg = _full(cfg)
    cfg["version"] = CONFIG_VERSION
    order = cfg["station_order"]
    if not order or len(order) > MAX_STATIONS:
        raise ValueError(f"1 to {MAX_STATIONS} stations")
    if len(set(order)) != len(order) or not all(STATION_ID.match(str(s)) for s in order):
        raise ValueError("station IDs must be S1, S2 ... and each only once")
    if not cfg["orders"]:
        raise ValueError("at least one scenario")
    for r, lv in cfg["orders"].items():
        if not re.match(r"^R\d{1,2}$", r):
            raise ValueError(f"scenario name '{r}' - use R1, R2 ...")
        if len(lv) != len(order) or any(x not in LEVELS for x in lv):
            raise ValueError(f"scenario {r} needs one level (A-D) for each of the {len(order)} stations")
        if len(order) == 4 and sorted(lv) != sorted(LEVELS):      # Nick's design: every level once
            raise ValueError(f"scenario {r} must use A, B, C and D exactly once")
    used = {sid: {cfg["orders"][r][i] for r in cfg["orders"]} for i, sid in enumerate(order)}
    for sid in order:
        st = cfg["stations"][sid]
        if not str(st.get("title", "")).strip():
            raise ValueError(f"{sid}: the station needs a name")
        if st.get("ll_side") not in ("left", "right", "none"):
            raise ValueError(f"{sid}: lab manager side must be left, right or none")
        for lv in sorted(used[sid]):                              # only the levels a scenario uses here
            if not str(st["levels"].get(lv, "")).strip():
                raise ValueError(f"{sid}: text for level {lv} is missing")
        for k in ("explain", "intro", "followup"):
            if not str(st.get(k, "")).strip():
                raise ValueError(f"{sid}: text '{k}' is missing")
    def clean_questions(st):
        qs = st.get("questions") if isinstance(st, dict) else None
        if isinstance(qs, str):
            qs = qs.splitlines()
        if isinstance(st, dict) and qs is not None:
            st["questions"] = [" ".join(str(q).split())[:200] for q in qs if str(q).strip()][:6]
    for sid in order:
        url = str(cfg["stations"][sid].get("survey_url") or "").strip()
        if url and not re.match(r"^https?://\S+$", url):
            raise ValueError(f"{sid}: questionnaire link must start with http:// or https://")
        cfg["stations"][sid]["survey_url"] = url
        clean_questions(cfg["stations"][sid])
        clean_questions(((cfg.get("en") or {}).get("stations") or {}).get(sid))
    vb = str(cfg.get("visit_base_url") or "").strip().rstrip("/")
    if vb and not re.match(r"^https?://[^\s/]+(:\d+)?$", vb):
        raise ValueError("audience page address: e.g. http://10.150.68.160:8000")
    cfg["visit_base_url"] = vb
    llm = cfg["llm"]
    if llm.get("provider") not in ("local", "openai"):
        raise ValueError("question window: provider must be local or openai")
    if not re.match(r"^[A-Za-z0-9._:\-]{2,80}$", str(llm.get("model", ""))):
        raise ValueError("question window: enter a model ID")
    llm["max_output_tokens"] = int(max(40, min(1000, int(llm.get("max_output_tokens", 120)))))
    cfg["point_seconds"] = max(0.5, min(6.0, float(cfg.get("point_seconds", 2.5))))
    cfg["question_seconds"] = int(max(15, min(300, int(cfg.get("question_seconds", 60)))))
    return cfg


def save_config(cfg: dict, path: str | None = None) -> dict:
    cfg = validate(cfg)
    path = path or CONFIG_FILE
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with _lock:
        with open(path + ".tmp", "w") as f:
            json.dump(cfg, f, indent=1, ensure_ascii=False)
        os.replace(path + ".tmp", path)
    return cfg


PLACEHOLDER = re.compile(r"\[(?!LL\]|P\]|P:|G:)([^\]]+)\]")
# body language markers in the texts (not spoken): [P] = point at the station's machine, [P:water tank] = at
# one of its marked parts, [G:invite] / [G:open] / [G:talk] = a hand gesture with this sentence
POINT_MARK = re.compile(r"\[P(?::([^\]]{1,40}))?\]")
GESTURE_MARK = re.compile(r"\[G:(talk|invite|open)\]")


def strip_marks(text: str) -> str:
    t = GESTURE_MARK.sub("", POINT_MARK.sub("", text))
    return re.sub(r"\s+([.,!?;:])", r"\1", re.sub(r"\s{2,}", " ", t)).strip()


def tx(cfg: dict, lang: str, key: str, sid: str | None = None):
    """Text in the session language; English falls back to German where a text is empty."""
    de = cfg["stations"][sid] if sid else cfg
    if lang == "en":
        en_root = cfg.get("en") or {}
        en = (en_root.get("stations") or {}).get(sid) or {} if sid else en_root
        v = en.get(key)
        if isinstance(v, dict):
            base = de.get(key) or {}
            return {k: (v.get(k) if str(v.get(k, "")).strip() else base.get(k, "")) for k in set(base) | set(v)}
        if v is not None and str(v).strip():
            return v
    return de.get(key, "")


def ll_name(cfg: dict, lang: str) -> str:
    return (cfg.get("en") or {}).get("ll_name") or cfg["ll_name"] if lang == "en" else cfg["ll_name"]


def fill(text: str, cfg: dict, sid: str | None, keep_ll: bool = True, lang: str = "de") -> str:
    """Placeholders -> the names set in Studio ([Programm 1] -> 'Pick & Place'). Unset ones lose their brackets.
    [LL] stays (pointing marker) unless keep_ll is False."""
    vals = (tx(cfg, lang, "values", sid) or {}) if sid else {}
    for k in sorted(vals, key=len, reverse=True):
        if str(vals[k]).strip():
            text = text.replace(k, str(vals[k]).strip())
    text = PLACEHOLDER.sub(r"\1", text)
    if not keep_ll:
        text = strip_marks(text.replace("[LL]", ll_name(cfg, lang)))
    return re.sub(r"(^|[.!?]\s+)([a-zäöü])", lambda m: m.group(1) + m.group(2).upper(), text)


def open_placeholders(cfg: dict, lang: str = "de") -> dict:
    """{station: [placeholder, ...]} still without a value - must be filled before the pilot."""
    out = {}
    for sid in cfg["station_order"]:
        vals = {k for k, v in (tx(cfg, lang, "values", sid) or {}).items() if str(v).strip()}
        texts = [tx(cfg, lang, k, sid) for k in ("explain", "intro", "followup", "info")]
        texts += list(tx(cfg, lang, "levels", sid).values()) + list((tx(cfg, lang, "ll", sid) or {}).values())
        found = []
        for t in texts:
            for m in PLACEHOLDER.finditer(t):
                ph = m.group(0)
                if ph not in vals and ph not in found:
                    found.append(ph)
        if found:
            out[sid] = found
    return out


def sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    return [p for p in parts if p]


# ---------------------------------------------------------------- session runner
PHASES = ("start", "welcoming", "ready", "arriving", "arrived", "explaining", "questions", "deciding",
          "await_reaction", "informing", "reacted", "following_up", "followed", "qr_prompt", "at_qr",
          "leaving", "done")
NEXT_ACTION = {"start": "welcome", "ready": "arrive", "arrived": "explain", "questions": "decision",
               "await_reaction": "reaction", "reacted": "followup", "followed": "qr", "at_qr": "next"}


class StudyRunner:
    """hw: say(text, lang) -> seconds, walk(dest, lang, should_stop) -> 'done' | reason,
    point(side, seconds) -> None/str, stop_motion()."""

    def __init__(self, hw, log_file: str | None = None, config=load_config, sleep=time.sleep,
                 clock=time.time, background: bool = True):
        self.hw, self.config, self.sleep, self.clock = hw, config, sleep, clock
        self.log_file = log_file or LOG_FILE
        self.background = background
        self.lock = threading.Lock()
        self._stop = threading.Event()
        self.busy = False
        self.cfg: dict | None = None
        self.q_opened: float | None = None
        self.machine: dict | None = None             # last machine search (camera) for this station
        self.ll_seen: dict | None = None             # last time the head camera saw the lab manager
        self._turned = None                          # (side, degrees) G1 turned to find him -> turn back
        self.lang = "de"
        self.asking = threading.Lock()                    # one tablet question at a time
        self.state = {"active": False, "say_now": "", "body": "", "last_q": "", "last_a": "", "survey_done": False, "session": None, "participant": "", "order": "", "lang": "de", "station_i": -1,
                      "station": None, "level": None, "phase": "idle", "message": "", "started": None,
                      "plan": []}

    # -- helpers
    def seq(self, part: str) -> str:
        """Sequence ID as in Nick's deck: S1-E1, S1-Q, S1-C, S1-E2, S1-QR ..."""
        return f"{self.state['station']}-{part}"

    def questions_left(self) -> int | None:
        if self.state["phase"] != "questions" or self.q_opened is None:
            return None
        return max(0, int(round(self.cfg["question_seconds"] - (self.clock() - self.q_opened))))

    def snapshot(self) -> dict:
        with self.lock:
            s = json.loads(json.dumps(self.state))
        s["busy"] = self.busy
        s["next_action"] = NEXT_ACTION.get(s["phase"]) if s["active"] and not self.busy else None
        s["questions_left"] = self.questions_left() if s["active"] else None
        if s["active"] and self.cfg and s["station"]:
            sid, lang = s["station"], self.lang
            st = self.cfg["stations"][sid]
            lv = s["level"]
            f = lambda t: fill(t, self.cfg, sid, keep_ll=False, lang=lang)  # noqa: E731
            t = lambda k: tx(self.cfg, lang, k, sid)  # noqa: E731
            s["script"] = {"intro": f(t("intro")), "text": f(t("levels")[lv]),
                           "info": f(t("info") or "") if lv == "D" else "",
                           "ll_line": f((t("ll") or {}).get(lv, "")), "level_name": LEVEL_NAMES[lv],
                           "decision": t("decision"), "title": t("title"),
                           "operator": fill(st.get("operator", ""), self.cfg, sid, keep_ll=False, lang=lang),
                           "seq": f"{sid}-{lv}", "ll_name": ll_name(self.cfg, lang)}
            s["suggested"] = [q for q in (tx(self.cfg, lang, "questions", sid) or []) if str(q).strip()][:6]
            s["survey_url"] = st.get("survey_url", "")
            # which screen the tablet shows: the visitor's during the question window and the questionnaire
            visitor = (s["phase"] == "questions" and (s["questions_left"] or 0) > 0) or \
                      (s["phase"] in ("qr_prompt", "at_qr") and not s.get("survey_done"))
            s["screen"] = "visitor" if visitor else "operator"
        return s

    def _set(self, **kw):
        with self.lock:
            self.state.update(kw)

    def log(self, event: str, text: str = "", seq: str = "", **extra):
        s = self.state
        rec = {"t": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(self.clock())), "ts": round(self.clock(), 3),
               "session": s["session"], "participant": s["participant"], "order": s["order"], "lang": self.lang,
               "station": s["station"], "level": s["level"], "seq": seq, "event": event, "text": text, **extra}
        os.makedirs(os.path.dirname(self.log_file), exist_ok=True)
        with open(self.log_file, "a") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def llm_mode(self) -> str:
        """'off' (no session), 'questions' (LLM allowed, max question_seconds) or 'blocked'."""
        if not self.state["active"]:
            return "off"
        if self.state["phase"] == "questions" and (self.questions_left() or 0) > 0:
            return "questions"
        return "blocked"

    def facts(self) -> tuple[str, str]:
        """(station name, E1 text) for the question window - never E2 (it names the outcome)."""
        sid, lang = self.state["station"], self.lang
        e1 = tx(self.cfg, lang, "explain", sid).replace(ASK, "").replace(ASK_EN, "").strip()
        return tx(self.cfg, lang, "title", sid), fill(e1, self.cfg, sid, keep_ll=False, lang=lang)

    # -- session
    def start(self, participant: str, order: str, lang: str = "de") -> dict:
        participant = re.sub(r"[^A-Za-z0-9_\-]", "", participant or "")[:30]
        if not participant:
            raise ValueError("Enter a participant ID (letters / numbers).")
        if self.state["active"]:
            raise RuntimeError("A session is running - finish or stop it first.")
        cfg = validate(self.config())
        if order not in cfg["orders"]:
            raise ValueError(f"unknown scenario {order}")
        if lang not in LANGS:
            raise ValueError("language must be de or en")
        self.lang = lang
        plan = [{"station": sid, "level": lv, "title": tx(cfg, lang, "title", sid)}
                for sid, lv in zip(cfg["station_order"], cfg["orders"][order])]
        self.cfg = cfg
        self._stop.clear()
        warn = []
        missing = [s for s in cfg["station_order"] if not cfg["stations"][s].get("place")]
        if missing:
            warn.append("Stations without a place (G1 will not walk there): " + ", ".join(missing))
        ph = open_placeholders(cfg, lang)
        if ph:
            warn.append("Open placeholders: " + "; ".join(f"{k} {', '.join(v)}" for k, v in ph.items()))
        gen = generic_in_use(cfg, lang)
        if gen:
            warn.append("Generic test texts (test only, real texts from Nick follow): " + ", ".join(gen))
        self._set(active=True, session=uuid.uuid4().hex[:8], participant=participant, order=order, lang=lang, station_i=0,
                  station=plan[0]["station"], level=plan[0]["level"], phase="start", plan=plan,
                  started=time.strftime("%Y-%m-%d %H:%M:%S"), message=" | ".join(warn))
        self.log("session_start", ", ".join(f"{p['station']}={p['level']}" for p in plan) + f" ({lang})")
        self.ll_seen = None
        if self.background:
            threading.Thread(target=self._track_ll, daemon=True).start()
        return self.snapshot()

    # -- keep looking for the lab manager the whole session (head camera), so G1 knows where he is
    #    even when he is not in the picture at the moment of pointing
    STANDING = ("arrived", "explaining", "questions", "deciding", "await_reaction", "informing", "reacted",
                "following_up", "followed", "qr_prompt", "at_qr", "start", "welcoming")

    def _track_ll(self, period: float = 0.8):
        session = self.state["session"]
        while self.state["active"] and self.state["session"] == session and not self._stop.is_set():
            t0 = self.clock()
            try:
                from app.services import face_service
                if face_service.active():
                    res = face_service.locate(tries=1)
                    if res.get("found"):
                        self._saw_ll(res["angle"], res["score"])
            except Exception:
                pass
            time.sleep(max(0.2, period - (self.clock() - t0)))

    def _saw_ll(self, angle: float, score: float):
        s = self.state
        self.ll_seen = {"angle": float(angle), "score": float(score), "t": self.clock(),
                        "station_i": s["station_i"], "standing": s["phase"] in self.STANDING}
        self._set(ll_seen={"angle": round(float(angle), 1), "t": time.time()})

    def _ll_recent(self, max_age: float = 90.0):
        """Last sighting at this station while G1 stood still (its heading has not changed since)."""
        seen = getattr(self, "ll_seen", None)
        if not seen or not seen["standing"] or seen["station_i"] != self.state["station_i"]:
            return None
        age = self.clock() - seen["t"]
        return (seen, age) if age <= max_age else None

    def action(self, name: str) -> dict:
        s = self.state
        if not s["active"]:
            raise RuntimeError("No session running.")
        if self.busy:
            raise RuntimeError("G1 is still doing the last step.")
        expected = NEXT_ACTION.get(s["phase"])
        if name != expected:
            raise RuntimeError(f"Next step is '{expected}', not '{name}'.")
        fn = {"welcome": self._welcome, "arrive": self._arrive, "explain": self._explain,
              "decision": self._decision, "reaction": self._reaction, "followup": self._followup,
              "qr": self._qr, "next": self._next}[name]
        self.busy = True
        if self.background:
            threading.Thread(target=self._wrap, args=(fn,), daemon=True).start()
        else:
            self._wrap(fn)
        return self.snapshot()

    def _wrap(self, fn):
        try:
            fn()
        except Exception as exc:
            self._set(message=f"error: {exc}")
            self.log("error", str(exc))
        finally:
            self.busy = False

    def goto(self, index: int) -> dict:
        """Operator: continue at another station (after a problem). Logged as a deviation."""
        s = self.state
        if not s["active"]:
            raise RuntimeError("No session running.")
        if self.busy:
            raise RuntimeError("G1 is still doing the last step.")
        if not 0 <= int(index) < len(s["plan"]):
            raise ValueError("unknown station")
        p = s["plan"][int(index)]
        self.log("deviation", f"operator jumped from {s['station']} to {p['station']}")
        self.q_opened = None
        self._set(station_i=int(index), station=p["station"], level=p["level"], phase="ready",
                  message=f"Jumped to {p['station']} - press Arrive", last_q="", last_a="", survey_done=False)
        return self.snapshot()

    def tablet_question(self, text: str, ask, source: str = "tablet") -> dict:
        """A visitor asks (tablet or own phone). ask(question, lang) -> answer (spoken by G1). Question window only."""
        q = " ".join(str(text or "").split())[:300]
        if len(q) < 3:
            raise ValueError("Please ask a whole question.")
        if self.llm_mode() != "questions":
            raise RuntimeError("Questions are possible only while the question window is open.")
        if not self.asking.acquire(blocking=False):
            raise RuntimeError("G1 is still answering the last question.")
        try:
            self.log("q_tablet" if source == "tablet" else "q_phone", q, seq=self.seq("Q"))
            self._set(last_q=q, last_a="…")
            answer = ask(q, self.lang) or ""
            self._set(last_a=answer)
            return self.snapshot()
        finally:
            self.asking.release()

    def visitor_view(self) -> dict:
        """What visitors' phones may see: no participant ID, scenario, levels or scripts."""
        s = self.snapshot()
        out = {"active": s["active"], "session": s["session"] if s["active"] else None, "lang": self.lang,
               "phase": s["phase"], "station_i": s["station_i"], "stations": len(s.get("plan") or []),
               "title": (s.get("script") or {}).get("title", ""), "questions_left": s.get("questions_left"), "questions_total": (self.cfg or {}).get("question_seconds", 60),
               "open": s["active"] and s["phase"] == "questions" and (s.get("questions_left") or 0) > 0,
               "suggested": s.get("suggested", []) if s["active"] else [], "last_q": s.get("last_q", ""),
               "last_a": s.get("last_a", ""), "say_now": s.get("say_now", "") if s["active"] else "",
               "station_title": (s.get("script") or {}).get("title", "") if s["active"] else "",
               "tour": [tx(self.cfg, self.lang, "title", p["station"]) for p in (s.get("plan") or [])]
               if s["active"] and self.cfg else [],
               "pointing_at": (s.get("body") or "")[len("pointing at "):]
               if s["active"] and str(s.get("body") or "").startswith("pointing at ") else "",
               "gesture": s.get("body", "") if s["active"] and s.get("body") in ("talking with the hands",
                                                                                 "inviting questions") else "",
               "survey": s["active"] and s["phase"] in ("qr_prompt", "at_qr") and not s.get("survey_done"),
               "survey_url": s.get("survey_url", "") if s["active"] else "", "busy": self.asking.locked()}
        return out

    def survey_done(self) -> dict:
        """The participant finished the questionnaire on the tablet -> the tablet goes back to the operator."""
        s = self.state
        if not s["active"] or s["phase"] not in ("qr_prompt", "at_qr"):
            raise RuntimeError("No questionnaire open right now.")
        if not s.get("survey_done"):
            self.log("survey_done", seq=self.seq("QR"))
            self._set(survey_done=True, message="Questionnaire done on the tablet - press Next on Nick's signal")
        return self.snapshot()

    def note(self, text: str) -> dict:
        """Deviation noted by the operator (deck slide 11: 'deviation' column)."""
        text = " ".join(str(text or "").split())[:300]
        if text and self.state["active"]:
            self.log("deviation", text)
        return self.snapshot()

    def stop(self, reason: str = "stopped by operator") -> dict:
        self._stop.set()
        try:
            self.hw.stop_motion()
        except Exception:
            pass
        if self.state["active"]:
            self.log("session_stop", reason)
        self._set(active=False, phase="idle", message=reason)
        return self.snapshot()

    # -- speaking with [LL] pointing
    def _speak(self, text: str, event: str, seq: str = "", talk: bool = False, point_first: bool = False):
        """Say a text sentence by sentence. [LL] -> point at the lab manager, [P]/[P:part] -> point at the
        machine / a part, [G:x] -> gesture; talk=True adds natural talking movements to the other sentences
        (explanations only - never the decision texts, so all conditions look the same)."""
        cfg, sid, lang = self.cfg, self.state["station"], self.lang
        st = cfg["stations"][sid]
        self.log(event + "_start", seq=seq)
        for k, sent in enumerate(sentences(fill(text, cfg, sid, keep_ll=True, lang=lang))):
            if self._stop.is_set():
                return
            moved = False
            if "[LL]" in sent and st.get("ll_side") in ("left", "right"):
                self._point_ll(st["ll_side"], cfg["point_seconds"], seq)
                moved = True
            pm = POINT_MARK.search(sent)
            if not moved and (pm or (point_first and k == 0)):
                moved = self._point_machine((pm.group(1) or "") if pm else "", seq)
            gm = GESTURE_MARK.search(sent)
            spoken = strip_marks(sent.replace("[LL]", ll_name(cfg, lang)))
            if not spoken:
                continue
            self._set(say_now=spoken)
            secs = float(self.hw.say(spoken, lang) or 0)
            if not moved and (gm or talk):
                self._gesture(gm.group(1) if gm else "talk", secs + 0.4, seq)
            self.log(event, spoken, seq=seq)
            self.sleep(max(0.0, secs))
            if self._turned:
                self.sleep(max(0.0, float(cfg["point_seconds"]) + 1.5 - secs))   # arms down first
                self._turn_home(seq)
        self._set(say_now="", body="")

    def _turn_to_find(self, side: str, fset: dict, seq: str):
        """G1 turns slowly towards the lab manager's side until the camera sees him (then he is in front of
        it). Returns (angle, how); the way back is done after the [LL] sentence (_turn_home)."""
        from app.services import face_service
        self._set(body="looking for the lab manager")
        self.log("turn_search", side, seq=seq)
        try:
            found, turned = self.hw.turn_search(side, fset["turn_max_deg"],
                                                lambda: face_service.locate(tries=1), self._stop.is_set,
                                                invert=fset["turn_invert"])
        except Exception as exc:
            self.log("turn_search", side, seq=seq, result=f"failed: {exc}")
            return None, f"side (turning refused: {exc})"
        self._turned = (side, turned)
        if found is None:
            self.log("turn_search", side, seq=seq, result="not found", how=f"turned {turned:.0f} deg")
            self._turn_home(seq)                             # back first, then point to the side as before
            return None, f"side (turned {turned:.0f} deg, not found)"
        self._saw_ll(found, 1.0)
        self.log("turn_search", side, seq=seq, result="found", how=f"turned {turned:.0f} deg, {found:+.0f} deg")
        return found, f"turned {turned:.0f} deg to {side}, camera {found:+.0f} deg"

    def _turn_home(self, seq: str):
        if not self._turned:
            return
        side, deg = self._turned
        self._turned = None
        if deg < 3:
            return
        from app.services import face_service
        try:
            self.hw.turn_by("right" if side == "left" else "left", deg, self._stop.is_set,
                            invert=face_service.load_settings()["turn_invert"])
            self.log("turn_back", f"{deg:.0f} deg", seq=seq)
        except Exception as exc:
            self.log("turn_back", f"{deg:.0f} deg", seq=seq, result=f"failed: {exc}")
            self._set(body=f"⚠ turning back: {exc}")

    def _gesture(self, name: str, seconds: float, seq: str = ""):
        fn = getattr(self.hw, "gesture", None)
        if fn is None:
            return
        try:
            why = fn(name, round(max(1.0, seconds), 1))
            self._set(body={"talk": "talking with the hands", "invite": "inviting questions",
                            "open": "open hands"}.get(name, name) if not why else f"⚠ arms: {why}")
            if why:
                self.log("gesture", name, seq=seq, result=why)
        except Exception as exc:
            self._set(body=f"⚠ arms: {exc}")
            self.log("gesture", name, seq=seq, result=f"failed: {exc}")

    def _point_machine(self, part: str, seq: str) -> bool:
        """Point at the station's machine (or one marked part) where the head camera sees it."""
        from app.services import object_service
        sid = self.state["station"]
        res = self.machine if (self.machine and self.machine.get("station") == sid
                               and self.clock() - self.machine.get("at", 0) < 20) else None
        if res is None:
            res = object_service.locate(sid)
            res["station"], res["at"] = sid, self.clock()
            self.machine = res
        if not res.get("found"):
            self.log("point_machine", part or "machine", seq=seq, result="not found", how=res.get("reason", ""))
            return False
        target, what = object_service.aim(res), "machine"
        if part:
            p = object_service.find_part(res, part)
            if p is None:
                self.log("point_machine", part, seq=seq, result="part not found", how="machine instead")
            else:
                target, what = object_service.aim(res, p), p["name"]
        fn = getattr(self.hw, "point_at", None)
        if fn is None:
            return False
        try:
            why = fn(target["yaw"], target["pitch"], 2.2, arm=target["arm"])
        except Exception as exc:
            why = f"failed: {exc}"
        self.log("point_machine", what, seq=seq, result=why or "ok",
                 how=f"camera {target['yaw']:+.0f}/{target['pitch']:+.0f} deg")
        self._set(body=f"pointing at {what}" if not why else f"⚠ arms: {why}")
        return not why

    def _point_ll(self, side: str, seconds: float, seq: str):
        """Point at the lab manager: where the head camera sees him (if face recognition is on and
        he is found), else to the side set for this station. Only angle/score are logged."""
        angle, how = None, "side"
        try:
            from app.services import face_service
            if face_service.active():
                res = face_service.locate()
                if res.get("found"):
                    angle, how = float(res["angle"]), f"camera {res['angle']:+.0f} deg (score {res['score']:.2f})"
                    self._saw_ll(res["angle"], res["score"])
                else:
                    recent = self._ll_recent()
                    if recent:                               # not in the picture now - but seen here before
                        seen, age = recent
                        angle = seen["angle"]
                        how = f"camera, seen {age:.0f} s ago at {angle:+.0f} deg"
                    else:
                        how = f"side (camera: {res.get('reason', 'not found')})"
                        fset = face_service.load_settings()
                        if fset["turn_to_find"] and hasattr(self.hw, "turn_search"):
                            angle, how = self._turn_to_find(side, fset, seq)
        except Exception as exc:
            how = f"side (camera error: {exc})"
        if self._turned and angle is not None:            # he is in front now -> point straight at him
            try:
                why = self.hw.point_at(angle, 5.0, seconds, arm="right" if angle >= 0 else "left")
                self.log("point_ll", side, seq=seq, result=why or "ok", how=how)
                if not why:
                    self._set(body="pointing at the lab manager")
                    return
            except Exception as exc:
                self.log("point_ll", side, seq=seq, result=f"failed: {exc}", how=how)
        try:
            why = self.hw.point(side, seconds, angle=angle)
            if why and angle is not None:                   # camera angle refused -> still try the side
                why2 = self.hw.point(side, seconds)
                how += f"; angle refused ({why}), side instead"
                why = why2
            self.log("point_ll", side, seq=seq, result=why or "ok", how=how)
        except Exception as exc:
            self.log("point_ll", side, seq=seq, result=f"failed: {exc}", how=how)

    # -- the steps
    def _welcome(self):
        self._set(phase="welcoming", message="")
        self._speak(tx(self.cfg, self.lang, "welcome"), "say", "W0")
        if not self._stop.is_set():
            self._set(phase="ready")

    def _arrive(self):
        st = self.cfg["stations"][self.state["station"]]
        self._set(phase="arriving", message=f"walking to {st['title']}")
        self.log("arrive_start", st.get("place", ""))
        res = "done"
        if st.get("place"):
            res = self.hw.walk(st["place"], self.lang, self._stop.is_set)
        if self._stop.is_set():
            return
        self.log("arrive_end", res)
        self._set(phase="arrived", message="" if res == "done" else f"walk: {res} (go on by hand if G1 is there)")

    def _explain(self):
        from app.services import object_service
        self._set(phase="explaining", message="")
        bl = object_service.load_settings()
        sid = self.state["station"]
        self.machine = None
        if object_service.load_meta(sid)["refs"]:          # look for the machine once, before talking
            res = object_service.locate(sid)
            res["station"], res["at"] = sid, self.clock()
            self.machine = res
            self.log("machine_seen" if res.get("found") else "machine_not_found", seq=self.seq("E1"),
                     how=(f"{res['yaw']:+.0f}/{res['pitch']:+.0f} deg, {res['inliers']} matches"
                          if res.get("found") else res.get("reason", "")))
        self._speak(tx(self.cfg, self.lang, "explain", sid), "say", self.seq("E1"),
                    talk=bl["gestures_explain"], point_first=bl["point_machine"] and bool(self.machine))
        if self._stop.is_set():
            return
        self.q_opened = self.clock()
        self.log("questions_open", seq=self.seq("Q"))
        if bl["gestures_questions"]:
            self._gesture("invite", 3.0, self.seq("Q"))
        self._set(phase="questions", message=f"Question window (max. {self.cfg['question_seconds']} s) - "
                                             "press Decision to close it")

    def _decision(self):
        sid, lang = self.state["station"], self.lang
        st = self.cfg["stations"][sid]
        lv = self.state["level"]
        self._set(phase="deciding", message="")
        self.log("questions_close", seq=self.seq("Q"))
        self._speak(tx(self.cfg, lang, "questions_close"), "say", self.seq("Q"))
        self._speak(tx(self.cfg, lang, "intro", sid), "say", self.seq(lv))
        self._speak(tx(self.cfg, lang, "levels", sid)[lv], "say", self.seq(lv))
        if self._stop.is_set():
            return
        self.log("decision_end", seq=self.seq(lv), level_name=LEVEL_NAMES[lv])
        line = fill((tx(self.cfg, lang, "ll", sid) or {}).get(lv, ""), self.cfg, sid, keep_ll=False, lang=lang)
        start = fill(st.get("operator", ""), self.cfg, sid, keep_ll=False, lang=lang)
        self._set(phase="await_reaction", message=f"{ll_name(self.cfg, lang)}: “{line}”  →  {start}  "
                                                  "Press 'Reply & start' when it has started.")

    def _reaction(self):
        sid, lv, lang = self.state["station"], self.state["level"], self.lang
        line = fill((tx(self.cfg, lang, "ll", sid) or {}).get(lv, ""), self.cfg, sid, keep_ll=False, lang=lang)
        self.log("ll_reply", line, seq=self.seq(lv))
        self.log("started", self.cfg["stations"][sid].get("operator", ""), seq=self.seq(lv))
        info = tx(self.cfg, lang, "info", sid) or ""
        if lv == "D" and info.strip():                  # S4 only: info line after the robot's start
            self._set(phase="informing")
            self._speak(info, "say", self.seq("D"))
        if self._stop.is_set():
            return
        self._set(phase="reacted", message="")

    def _followup(self):
        self._set(phase="following_up", message="")
        from app.services import object_service
        self._speak(tx(self.cfg, self.lang, "followup", self.state["station"]), "say", self.seq("E2"),
                    talk=object_service.load_settings()["gestures_explain"])
        if not self._stop.is_set():
            self._set(phase="followed")

    def _qr(self):
        self._set(phase="qr_prompt", message="")
        self._speak(tx(self.cfg, self.lang, "qr_text"), "say", self.seq("QR"))
        if not self._stop.is_set():
            self._set(phase="at_qr", message="Participant scans the QR code - press Next when Herr Tugarin signals")

    def _next(self):
        i = self.state["station_i"] + 1
        self.log("station_end")
        self._set(phase="leaving", message="")
        if i >= len(self.state["plan"]):
            self._speak(tx(self.cfg, self.lang, "farewell"), "say", "F0")
            self.log("session_end")
            self._set(phase="done", active=False, message="Session finished")
            return
        self._speak(tx(self.cfg, self.lang, "transition"), "say", f"T{i}")
        if self._stop.is_set():
            return
        p = self.state["plan"][i]
        self.q_opened = None
        self._set(station_i=i, station=p["station"], level=p["level"], phase="ready", message="", last_q="", last_a="",
                  survey_done=False)

    # -- question window answer (provider openai); local provider goes through interaction_service
    def answer_question(self, question: str, post=None) -> str:
        if self.llm_mode() != "questions":
            return ""
        llm = self.cfg["llm"]
        name, facts = self.facts()
        question = " ".join(str(question or "").split())[:500]
        try:
            answer = openai_answer(question, name, facts, llm["model"], llm["max_output_tokens"], post=post,
                                   lang=self.lang)
        except Exception as exc:
            self.log("q_error", str(exc)[:200], seq=self.seq("Q"))
            answer = ""
        answer = answer or (FALLBACK_ANSWER_EN if self.lang == "en" else FALLBACK_ANSWER)
        try:
            from app.services import object_service
            if object_service.load_settings()["gestures_questions"]:      # talking hands while G1 answers
                self._gesture("talk", min(25.0, 1.0 + len(answer.split()) / 2.4), self.seq("Q"))
        except Exception:
            pass
        self.log("q_ask", question, seq=self.seq("Q"))
        self.log("q_answer", answer, seq=self.seq("Q"), model=llm["model"])
        return answer


def openai_answer(question: str, station: str, facts: str, model: str, max_tokens: int, post=None,
                  lang: str = "de") -> str:
    """OpenAI Responses API with Nick's system prompt. Key only from OPENAI_API_KEY."""
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not key:
        raise RuntimeError("OPENAI_API_KEY is not set")
    prompt = OPENAI_PROMPT_EN if lang == "en" else OPENAI_PROMPT
    body = {"model": model, "instructions": prompt.replace("{STATION_NAME}", station)
            .replace("{STATION_FACTS}", facts), "input": question, "max_output_tokens": max_tokens}
    if post is None:
        import urllib.request

        def post(url, data, headers):
            req = urllib.request.Request(url, data=json.dumps(data).encode(), headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=12) as r:
                return json.loads(r.read().decode())
    res = post("https://api.openai.com/v1/responses", body,
               {"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    texts = []
    for item in res.get("output") or []:
        for c in item.get("content") or []:
            if c.get("type") == "output_text" and c.get("text"):
                texts.append(c["text"])
    return " ".join(" ".join(texts).split()) or str(res.get("output_text") or "").strip()


# ---------------------------------------------------------------- log export
def read_log(path: str | None = None) -> list[dict]:
    out = []
    try:
        with open(path or LOG_FILE) as f:
            for ln in f:
                try:
                    out.append(json.loads(ln))
                except ValueError:
                    pass
    except OSError:
        pass
    return out


def sessions(path: str | None = None) -> list[dict]:
    by: dict[str, dict] = {}
    for r in read_log(path):
        s = by.setdefault(r.get("session") or "?", {"session": r.get("session"), "participant": r.get("participant"),
                                                    "order": r.get("order"), "start": r.get("t"), "end": r.get("t"),
                                                    "events": 0, "finished": False, "notes": 0})
        s["end"] = r.get("t")
        s["events"] += 1
        s["finished"] = s["finished"] or r.get("event") == "session_end"
        s["notes"] += r.get("event") in ("operator_note", "deviation")
    return sorted(by.values(), key=lambda s: s["start"] or "", reverse=True)


CSV_FIELDS = ["t", "participant", "scenario", "station", "level", "seq", "event", "text", "result", "how", "lang", "session"]


def to_csv(session: str | None = None, path: str | None = None) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=CSV_FIELDS, extrasaction="ignore")
    w.writeheader()
    for r in read_log(path):
        if session and r.get("session") != session:
            continue
        w.writerow({**r, "scenario": r.get("order", "")})
    return buf.getvalue()


# ---------------------------------------------------------------- robot wiring
class StudyHw:
    def __init__(self):
        from app.services.show_service import RobotHw
        self.robot = RobotHw()

    def say(self, text, lang):
        return self.robot.say(text, lang)

    def walk(self, dest, lang, should_stop):
        ok, why = self.robot.preflight("walk")
        if not ok:
            return f"not safe to move: {why}"
        return self.robot.walk(dest, lang, should_stop)

    TURN_SPEED = 0.5                 # of teleop's 0.40 rad/s -> ~11.5 deg/s, slow and calm

    def _turn_session(self):
        ok, why = self.robot.preflight("walk")
        if not ok:
            raise RuntimeError(f"not safe to turn: {why}")
        from app.services.teleop_session import TeleopSession
        s = TeleopSession(operator="Robo Studio study")
        s.open()
        return s

    def turn_search(self, direction, max_deg, look, should_stop, invert=False):
        """Turn slowly on the spot towards `direction` (left/right) and look. Stops when look() finds him
        near the middle of the picture. Returns (angle or None, degrees turned)."""
        import math
        rate = 0.40 * self.TURN_SPEED * 180.0 / math.pi
        sign = (1.0 if direction == "left" else -1.0) * (-1.0 if invert else 1.0)
        s = self._turn_session()
        turned, found = 0.0, None
        try:
            t = time.monotonic()
            s.move(0.0, 0.0, sign * self.TURN_SPEED)
            while turned < max_deg and not should_stop():
                res = look()
                now = time.monotonic()
                turned += rate * (now - t)
                t = now
                if not s.alive or s.estop():
                    break
                if res.get("found"):
                    a = float(res["angle"])
                    found = a
                    if abs(a) <= 12.0:
                        break
                time.sleep(0.05)
        finally:
            s.halt()
            time.sleep(0.4)
            s.close()
        return found, min(turned, max_deg)

    def turn_by(self, direction, deg, should_stop, invert=False):
        import math
        rate = 0.40 * self.TURN_SPEED * 180.0 / math.pi
        sign = (1.0 if direction == "left" else -1.0) * (-1.0 if invert else 1.0)
        s = self._turn_session()
        try:
            s.move(0.0, 0.0, sign * self.TURN_SPEED)
            end = time.monotonic() + max(0.0, deg) / rate
            while time.monotonic() < end and not should_stop() and s.alive and not s.estop():
                time.sleep(0.05)
        finally:
            s.halt()
            time.sleep(0.4)
            s.close()

    def point_at(self, yaw, pitch, seconds, arm=None):
        from app.services import robot_hub
        code, body = robot_hub.post_json(f"{robot_hub.PICK}/api/arm/point_side",
                                         {"yaw": round(float(yaw), 1), "pitch": round(float(pitch), 1),
                                          "seconds": seconds, "arm": arm}, timeout=3)
        return None if code == 200 else (body or {}).get("detail") or f"HTTP {code}"

    def gesture(self, name, seconds):
        from app.services import robot_hub
        code, body = robot_hub.post_json(f"{robot_hub.PICK}/api/arm/gesture", {"name": name, "seconds": seconds},
                                         timeout=3)
        return None if code == 200 else (body or {}).get("detail") or f"HTTP {code}"

    def point(self, side, seconds, angle=None):
        from app.services import robot_hub
        body = {"side": side, "seconds": seconds}
        if angle is not None:
            body["angle"] = round(float(angle), 1)
        code, body = robot_hub.post_json(f"{robot_hub.PICK}/api/arm/point_side", body, timeout=3)
        return None if code < 400 else f"refused: {(body or {}).get('detail', code)}"

    def stop_motion(self):
        self.robot.stop_motion()


runner: StudyRunner | None = None


def get_runner() -> StudyRunner:
    global runner
    if runner is None:
        runner = StudyRunner(StudyHw())
    return runner


def llm_mode() -> str:
    return runner.llm_mode() if runner is not None else "off"


def llm_rule(lang: str | None) -> str | None:
    return STUDY_RULE.get(lang or "de", STUDY_RULE["de"]) if llm_mode() == "questions" else None


def llm_provider() -> str:
    """'openai' only while the question window is open AND it is chosen in the settings."""
    if runner is None or llm_mode() != "questions" or not runner.cfg:
        return "local"
    if runner.cfg["llm"].get("provider") == "openai" and os.environ.get("OPENAI_API_KEY", "").strip():
        return "openai"
    return "local"                                   # no key on the Thor -> local model instead of failing


def answer_question(question: str) -> str:
    return runner.answer_question(question) if runner is not None else ""


def session_lang() -> str:
    return runner.lang if runner is not None and runner.state.get("active") else "de"


# ---------------------------------------------------------------- audience page (visitors' own phones)
def lab_ip() -> str | None:
    """The Thor's address on the lab network (not loopback, docker, robot net 192.168.123.x or USB 192.168.55.x)."""
    import subprocess
    try:
        out = subprocess.run(["ip", "-o", "-4", "addr"], stdout=subprocess.PIPE, text=True, timeout=3).stdout
    except Exception:
        return None
    for line in out.splitlines():
        m = re.search(r"inet (\d+\.\d+\.\d+\.\d+)/", line)
        if not m:
            continue
        ip = m.group(1)
        if ip.startswith(("127.", "172.", "192.168.123.", "192.168.55.", "169.254.")):
            continue
        return ip
    return None


AUDIENCE_URL_FILE = os.path.join(_DATA, "audience_url.txt")     # written by audience/run_audience.sh


def online_base(path: str | None = None) -> str:
    """https address of the secure online link (Cloudflare tunnel) if it is running, else ''."""
    try:
        with open(path or AUDIENCE_URL_FILE) as f:
            url = f.read().strip()
        return url if re.match(r"^https://[a-z0-9-]+\.trycloudflare\.com$", url) else ""
    except OSError:
        return ""


def visit_url(cfg: dict, session: str | None, request_host: str = "", online: str | None = None) -> str:
    perm = ""
    try:
        from app.services import lab_visit_service
        perm = lab_visit_service.public_base()          # fixed Tailscale address, if set up
    except Exception:
        pass
    base = cfg.get("visit_base_url") or perm or (online_base() if online is None else online)
    if not base:
        host = lab_ip() or (request_host.split(":")[0] if request_host else "localhost")
        base = f"http://{host}:8000"
    return f"{base}/visit" + (f"?s={session}" if session else "")


def qr_png(text: str, scale: int = 10, border: int = 4) -> bytes | None:
    """QR code as PNG (OpenCV). None if this OpenCV has no QR encoder."""
    try:
        import cv2
        img = cv2.QRCodeEncoder.create().encode(text)
        img = cv2.resize(img, (img.shape[1] * scale, img.shape[0] * scale), interpolation=cv2.INTER_NEAREST)
        img = cv2.copyMakeBorder(img, border * scale, border * scale, border * scale, border * scale,
                                 cv2.BORDER_CONSTANT, value=255)
        ok, buf = cv2.imencode(".png", img)
        return buf.tobytes() if ok else None
    except Exception:
        return None
