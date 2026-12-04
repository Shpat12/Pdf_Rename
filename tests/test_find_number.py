import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np  # noqa: E402

import pdf_rename as P  # noqa: E402

CASES = {
    "NR. 1-2/0274807": "1-2/0274807",
    "NR.1-2/0274807": "1-2/0274807",
    "Nr: 4-2/027487": "4-2/027487",
    "NR. l-2/O274807": "1-2/0274807",      # gabime tipike OCR
    "NR. 1 - 2 / 0274807": "1-2/0274807",
    "201-85/201241": None,                 # pa ankoren NR -> s'pranohet
    "Dt: 02/12/2026": None,
    "NRB 70032259 NUI/NRF 810483470": None,
    "NR TVSH 811377177": None,
}


def test_regex():
    for text, expected in CASES.items():
        hit = P.find_number([text])
        assert (hit[0] if hit else None) == expected, text


def test_split_boxes():
    boxes = [[[0, 0], [40, 0], [40, 30], [0, 30]], [[50, 0], [300, 0], [300, 30], [50, 30]]]
    assert P.find_number(["NR.", "1-2/0274802"], boxes, [0.99, 0.98])[0] == "1-2/0274802"


def test_anchor_same_line_only():
    # "NR." vertikal mbi numrin vertikal (faqe e rrotulluar): pranohet
    boxes = [[[0, 0], [30, 0], [30, 40], [0, 40]], [[0, 50], [30, 50], [30, 300], [0, 300]]]
    assert P.find_number(["NR.", "1-2/0274802"], boxes, [0.99, 0.98])[0] == "1-2/0274802"
    # Numri tjeter i faqes ne nje rresht tjeter (kur numri i vertete s'lexohet): s'pranohet
    boxes = [[[0, 0], [40, 0], [40, 30], [0, 30]], [[50, 200], [300, 200], [300, 230], [50, 230]]]
    assert P.find_number(["NR.", "201-85/201241"], boxes, [0.99, 1.0]) is None


def test_digit_confidence():
    text = "NR. 1-2/0274807"
    conf = np.full(len(text), 0.99)
    conf[text.index("4")] = 0.55  # nje shifer e paqarte, mesatarja mbetet e larte
    hit = P.find_number([text], None, [float(conf.mean())], [conf])
    assert hit[0] == "1-2/0274807" and abs(min(hit[3]) - 0.55) < 1e-9
    # leximi i dyte e sheh qarte ate shifer -> e qarte; i pasigurt edhe ai -> e paqarte
    assert P.digits_unclear(hit[3], [0.99] * len(hit[3])) > 0.9
    assert P.digits_unclear(hit[3], [0.6] * len(hit[3])) < 0.75


def test_other_numbers():
    texts = ["Fature korrigjuese per faturen NR. 1-2/0274700", "NR. 1-2/0274807", "NR TVSH 811377177"]
    assert P.other_numbers(texts) == {"1-2/0274700", "1-2/0274807"}
    assert P.other_numbers(texts, skip={1}) == {"1-2/0274700"}
    boxes = [[[0, 0], [100, 0], [100, 10], [0, 10]], [[500, 0], [600, 0], [600, 10], [500, 10]], [[0, 50], [90, 50], [90, 60], [0, 60]]]
    assert P.other_numbers(texts, boxes=boxes, near=(450, -5, 650, 20)) == {"1-2/0274700"}


def test_filename():
    assert P.to_filename("1-2/0274807") == "0274807.pdf"
    assert P.to_filename("4-2/027487") == "027487.pdf"


if __name__ == "__main__":
    test_regex(); test_split_boxes(); test_anchor_same_line_only(); test_digit_confidence()
    test_other_numbers(); test_filename(); print("OK")
