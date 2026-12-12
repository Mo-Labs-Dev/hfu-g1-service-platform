""""Where are we?": floor plan positions 0..1, nearest place, robot off the map -> no position."""
import numpy as np

from app.services import destinations_service, robot_hub, where_service as ws
from app.services import lab_map_service


class FakeMap:
    def __init__(self):
        g = np.full((200, 300), 205, np.uint8)        # unknown
        g[50:150, 50:250] = 255                       # floor 10 m x 5 m at 0.05 m/px
        g[50, 50:250] = 0
        self._grid = g

    def _load(self):
        pass

    def info(self):
        return {"width_px": 300, "height_px": 200, "resolution": 0.05, "origin": [0.0, 0.0],
                "content_px": [50, 50, 250, 150]}

    def content_px(self):
        return [50, 50, 250, 150]

    def combine_live(self, gp, lp):
        return {"pose": lp}


def setup(monkeypatch, pose):
    monkeypatch.setattr(lab_map_service, "lab_map", FakeMap())
    monkeypatch.setattr(destinations_service, "list_all", lambda: [
        {"name": "coffee_mac3", "x": 4.0, "y": 5.0, "title_en": "Coffee machine", "title_de": "Kaffeemaschine"},
        {"name": "kitchen", "x": 10.0, "y": 6.0, "title_en": "Kitchen"},
        {"name": "far_away", "x": 100.0, "y": 100.0, "title_en": "Elsewhere"}])
    monkeypatch.setattr(robot_hub, "guide_pose", lambda: None)
    monkeypatch.setattr(robot_hub, "loc_pose", lambda: pose)
    ws._cache.update(png=None, t=0.0)


def test_at_the_coffee_machine(monkeypatch):
    setup(monkeypatch, {"x": 4.5, "y": 5.5, "yaw": 0.0})
    d = ws.where("de")
    assert d["here"]["title"] == "Kaffeemaschine" and d["here"]["at"] is True
    assert [p["name"] for p in d["places"]] == ["coffee_mac3", "kitchen"]          # off-map place dropped
    coffee = d["places"][0]
    assert 0 <= coffee["u"] <= 1 and 0 <= coffee["v"] <= 1
    assert abs(d["robot"]["u"] - (4.5 / 0.05 - 50) / 200) < 0.01


def test_near_and_unknown(monkeypatch):
    setup(monkeypatch, {"x": 7.0, "y": 6.0, "yaw": 1.0})
    d = ws.where("en")
    assert d["here"]["title"] == "Kitchen" and d["here"]["at"] is False and d["here"]["distance_m"] == 3.0
    setup(monkeypatch, None)
    d = ws.where("en")
    assert d["robot"] is None and d["here"] is None and d["places"]


def test_floor_png_is_cropped(monkeypatch):
    import cv2
    setup(monkeypatch, None)
    png = ws.floor_png()
    img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_UNCHANGED)
    assert img.shape[1] / img.shape[0] == 2.0 and img.shape[2] == 4
