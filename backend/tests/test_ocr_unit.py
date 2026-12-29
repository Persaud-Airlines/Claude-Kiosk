"""Unit tests for name-extraction heuristics (engine independent)."""
from app.services.ocr import OcrLine, extract_names, parse_card_payload
from app.services.students import clean_person_name, normalize_name


def L(text, h=40, conf=0.95, y=0):
    return OcrLine(text=text, confidence=conf, height=h, y=y)


def test_label_split_fr():
    c = extract_names([L("Nom: TREMBLAY", y=10), L("Prénom: Émilie", y=60)])
    assert (c[0].first, c[0].last) == ("Émilie", "TREMBLAY")


def test_comma_layout():
    c = extract_names([L("LAKEVIEW SECONDARY SCHOOL", 30), L("Taylor, Jordan", 50, y=100)])
    assert (c[0].first, c[0].last) == ("Jordan", "Taylor")


def test_full_label_with_particle():
    c = extract_names([L("Student Name: Lucas De Silva")])
    assert (c[0].first, c[0].last) == ("Lucas", "De Silva")


def test_school_name_not_chosen():
    c = extract_names([L("Lakeview Secondary School", 50), L("Jordan Taylor", 45, y=100), L("Grade 11", 20, y=200)])
    assert (c[0].first, c[0].last) == ("Jordan", "Taylor")


def test_qr_payloads():
    assert parse_card_payload('{"first_name":"Ana","last_name":"Lopez","student_number":"123456"}')["last_name"] == "Lopez"
    assert parse_card_payload("Lopez,Ana,1234567") == {"last_name": "Lopez", "first_name": "Ana", "student_number": "1234567"}


def test_name_cleaning():
    assert clean_person_name("  o'BRIEN ") == "O'Brien"
    assert clean_person_name("mcdonald-SMITH") == "McDonald-Smith"
    assert normalize_name("Émilie", "Côté") == "emilie cote"


def _card() -> bytes:
    from make_test_card import make_card_jpeg  # scripts/

    return make_card_jpeg("Jordan", "Taylor", "300123456")


def test_simultaneous_scans_do_not_slow_each_other_down():
    """Regression: two kiosks scanning at the same moment used to take 39 seconds instead of under one."""
    import threading
    import time

    from app.services.ocr import analyze_card_image

    card = _card()
    analyze_card_image(card)  # start the engine
    results = []
    threads = [threading.Thread(target=lambda: results.append(analyze_card_image(card))) for _ in range(4)]
    started = time.monotonic()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert [r.first_name for r in results] == ["Jordan"] * 4
    assert time.monotonic() - started < 9, "a kiosk gives up after 9 seconds"


def test_a_failed_read_is_a_missed_frame_not_an_error(monkeypatch):
    from app.services import ocr

    class Broken:
        name = "tesseract"

        def read(self, image):
            raise RuntimeError("Tesseract process timeout")

    monkeypatch.setattr(ocr, "get_engine", lambda: Broken())
    r = ocr.analyze_card_image(_card())
    assert r.detected is False and r.reason == "ocr_failed"


def test_card_language_comes_from_settings(monkeypatch):
    from app.core.config import get_settings
    from app.services.ocr import TesseractEngine

    monkeypatch.setattr(get_settings(), "tesseract_lang", "eng + klingon")
    assert TesseractEngine()._lang == "eng"  # languages that are not installed are skipped, not fatal


def test_surname_on_its_own_line_keeps_the_first_name():
    lines = [L("Noah", y=100), L("Van Dijk", y=150)]
    best = extract_names(lines)[0]
    assert (best.first, best.last) == ("Noah", "Van Dijk")
    # ... but Van is also a first name.
    best = extract_names([L("Van Nguyen", y=100)])[0]
    assert (best.first, best.last) == ("Van", "Nguyen")


def test_image_noise_is_not_a_confident_name():
    from app.core.config import get_settings

    assert all(c.score < get_settings().ocr_min_confidence for c in extract_names([L("ht Ig", conf=0.9)]))


def test_slightly_out_of_focus_cards_are_read():
    """A small fixed-focus webcam is rarely perfectly sharp. These used to be refused as too blurry."""
    import cv2
    import numpy as np

    from app.services.ocr import analyze_card_image

    img = cv2.imdecode(np.frombuffer(_card(), np.uint8), cv2.IMREAD_COLOR)
    soft = cv2.imencode(".jpg", cv2.GaussianBlur(img, (0, 0), 1.5))[1].tobytes()
    r = analyze_card_image(soft)
    assert (r.first_name, r.last_name) == ("Jordan", "Taylor") and r.confidence >= 0.6
    hopeless = cv2.imencode(".jpg", cv2.GaussianBlur(img, (0, 0), 6))[1].tobytes()
    assert analyze_card_image(hopeless).detected is False
