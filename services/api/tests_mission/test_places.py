from app.services import destinations_service as dest
from app.services import show_service


def test_info_is_kept_when_place_is_moved(tmp_path):
    f = str(tmp_path / "d.json")
    dest.upsert({"title_en": "3D printing", "x": 1, "y": 2}, f)
    dest.update_info("3d_printing", {"about_en": "Students print parts here.", "safety_en": "The nozzle is hot.",
                                     "contact": "the lab staff"}, f)
    dest.upsert({"name": "3d_printing", "title_en": "3D printing", "x": 1.5, "y": 2}, f)     # moved on Lab Map
    d = dest.get("3d_printing", f)
    assert d["x"] == 1.5 and d["about_en"] == "Students print parts here." and d["info_updated"]
    dest.update_info("3d_printing", {"safety_en": ""}, f)                                   # cleared
    assert "safety_en" not in dest.get("3d_printing", f)


def test_explain_text_en_de_and_fallbacks():
    d = {"name": "kitchen", "title_en": "Kitchen", "title_de": "Küche", "about_en": "Coffee and lunch.",
         "safety_en": "Hot water.", "contact": "Anna"}
    en = dest.explain_text(d, "en", "Please take a cup.")
    assert en == "Coffee and lunch. Please note: Hot water. If you need help here, please ask Anna. Please take a cup."
    de = dest.explain_text(d, "de")
    assert de.startswith("Coffee and lunch.") and "Bitte beachten Sie: Hot water." in de and "fragen Sie Anna" in de
    assert dest.explain_text({"name": "entrance", "title_en": "Entrance", "title_de": "Eingang"}, "de") == "Das ist Eingang."


def test_explain_step_is_validated_and_labelled():
    s = show_service.clean_step({"type": "explain", "destination": "cobot", "extra_en": "Show the gripper."})
    assert s == {"type": "explain", "destination": "cobot", "extra_en": "Show the gripper.", "extra_de": ""}
    assert show_service.step_label(s) == "Explain cobot"
    try:
        show_service.clean_step({"type": "explain"})
        assert False
    except ValueError:
        pass


def test_photo_upload_resize_and_delete(tmp_path):
    import cv2
    import numpy as np
    f = str(tmp_path / "d.json")
    dest.upsert({"title_en": "Office H 1.03", "x": 0, "y": 0}, f)
    img = np.full((3000, 2000, 3), 200, np.uint8)
    ok, png = cv2.imencode(".png", img)
    d = dest.save_photo("office_h_1_03", png.tobytes(), f)
    assert d["photo"]
    out = cv2.imread(dest.photo_path("office_h_1_03", f))
    assert max(out.shape[:2]) == 1280                                  # shrunk, still upright
    dest.upsert({"name": "office_h_1_03", "title_en": "Office H 1.03", "x": 1, "y": 0}, f)
    assert dest.get("office_h_1_03", f)["photo"] == d["photo"]          # moving keeps the photo
    try:
        dest.save_photo("office_h_1_03", b"not a picture", f)
        assert False
    except ValueError:
        pass
    dest.delete_photo("office_h_1_03", f)
    assert "photo" not in dest.get("office_h_1_03", f)
    dest.save_photo("office_h_1_03", png.tobytes(), f)
    dest.delete("office_h_1_03", f)
    import os
    assert not os.path.exists(dest.photo_path("office_h_1_03", f))      # place deleted -> photo too
