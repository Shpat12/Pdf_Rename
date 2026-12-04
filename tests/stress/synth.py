"""Fatura sintetike: numri i nje fature te vertete fshihet dhe shkruhet nje numer i ri
(i njejti vend, madhesi, drejtim dhe ngjyre boje), qe te testohen te 10 shifrat."""
import numpy as np
import cv2
from PIL import Image, ImageDraw, ImageFont

from common import find_font

FONT = find_font(bold=True)


def ink_bbox(gray, box_px, pad=10):
    x0, y0, x1, y1 = box_px
    c = gray[max(0, y0 - pad):y1 + pad, max(0, x0 - pad):x1 + pad]
    ink = c < 128
    cols, rows = np.where(ink.any(0))[0], np.where(ink.any(1))[0]
    ox, oy = max(0, x0 - pad), max(0, y0 - pad)
    return (ox + cols.min(), oy + rows.min(), ox + cols.max() + 1, oy + rows.max() + 1,
            float(np.median(c[ink])), float(np.median(c[~ink])))


def render_line(text, cap_h, length=None):
    """Teksti horizontal si maske (0..1), me lartesi shkronjash cap_h piksel."""
    size = 10
    while True:
        f = ImageFont.truetype(FONT, size)
        b = f.getbbox("N")
        if b[3] - b[1] >= cap_h:
            break
        size += 1
    b = f.getbbox(text)
    im = Image.new("L", (b[2] - b[0] + 8, b[3] - b[1] + 8), 0)
    ImageDraw.Draw(im).text((4 - b[0], 4 - b[1]), text, font=f, fill=255)
    m = np.asarray(im, np.float32) / 255
    ys, xs = np.where(m > 0.3)
    m = m[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    if length:  # shtrije/ngjeshe pak qe te zere te njejtin vend si origjinali
        m = cv2.resize(m, (int(length), m.shape[0]), interpolation=cv2.INTER_AREA)
    return m


def replace_number(img, box_norm, text, orig_text, rng=None):
    """Kthen (kopjen e faqes me `text` ne vend te numrit, kutia e re).
    Numri vertikal supozohet se lexohet nga lart poshte (si te faturat e testit)."""
    rng = rng or np.random.default_rng(0)
    H, W = img.shape[:2]
    bx = (int(box_norm[0] * W), int(box_norm[1] * H), int(box_norm[2] * W), int(box_norm[3] * H))
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    x0, y0, x1, y1, ink, bg = ink_bbox(gray, bx)
    vertical = (y1 - y0) > (x1 - x0)
    out = img.copy()
    e = 4  # fshi numrin e vjeter (letra + pak zhurme si te skaneri)
    patch = out[y0 - e:y1 + e, x0 - e:x1 + e]
    patch[:] = np.clip(bg + rng.normal(0, 2, patch.shape), 0, 255).astype(np.uint8)
    cap_h = (x1 - x0) if vertical else (y1 - y0)
    orig_len = (y1 - y0) if vertical else (x1 - x0)
    m = render_line(text, cap_h, length=orig_len * len(text) / len(orig_text))
    if vertical:
        m = np.rot90(m, -1)  # 90 grade sipas akrepave: lexohet nga lart poshte
    m = cv2.GaussianBlur(m, (0, 0), 0.7)
    h, w = m.shape
    if vertical:
        ys, xs = y0, x0 + (cap_h - w) // 2
    else:
        ys, xs = y0 + (cap_h - h) // 2, x0
    h, w = min(h, H - ys), min(w, W - xs)
    reg = out[ys:ys + h, xs:xs + w].astype(np.float32)
    a = m[:h, :w, None]
    out[ys:ys + h, xs:xs + w] = np.clip(reg * (1 - a) + ink * a, 0, 255).astype(np.uint8)
    return out, (xs / W, ys / H, (xs + w) / W, (ys + h) / H)


# Numrat e testit: cdo shifer ne cdo pozicion, ciftet qe ngaterrohen, shifra te perseritura,
# numra afer serise, prefikse dhe gjatesi te tjera.
NUMBERS = (
    [f"1-2/{''.join(str((i + k) % 10) for k in range(7))}" for i in range(10)]
    + ["1-2/" + n for n in ("1717171", "7171717", "3838383", "8383838", "5656565", "6565656", "6969696",
                            "9696969", "0808080", "8989898", "0909090", "2727272", "4141414", "1111111",
                            "7777777", "3333333", "9999999", "0000001", "6666666")]
    + ["1-2/" + n for n in ("0274813", "0274869", "0274931", "0275136", "0279963", "0281119")]
    + ["4-2/0274807", "12-3/0274807", "1-12/0274807", "2-1/0001936", "1-2/274807", "1-2/02748073"]
)
