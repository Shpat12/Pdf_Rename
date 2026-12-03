import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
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


def test_filename():
    assert P.to_filename("1-2/0274807", "NR. ", "_") == "NR. 1-2_0274807.pdf"
    assert P.to_filename("1-2/0274807", "NR. ", "-") == "NR. 1-2-0274807.pdf"


if __name__ == "__main__":
    test_regex(); test_split_boxes(); test_filename(); print("OK")
