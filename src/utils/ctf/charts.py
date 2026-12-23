"""The pictures: the website's charts and card art, drawn for Discord's dark background. All return PNG bytes."""
import io
import math
from functools import cache

from PIL import Image, ImageDraw, ImageFont

from .cards import ASSETS, BY_ID, DATA
from .fmt import clock, count, fixed, half_up, ordinal
from .insights import MEASURES, average, place_of, shape
from .timeline import Stretch

BG, PANEL, LINE, INK, MUTE = "#16131a", "#1e1a24", "#4a4353", "#f3eff6", "#aea5b8"
HEAT, DRAW = "#cdb9e0", "#b86cc0"
TEAM = {"red": "#e5484d", "blue": "#3b82f6"}
# The two players of a comparison
PAIR = ("#cb8a2a", "#2ba090")
WIDTH = 1000
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


@cache
def font(size: int):
    return ImageFont.load_default(size)


def rgb(color: str) -> tuple[int, int, int]:
    return tuple(int(color[i : i + 2], 16) for i in (1, 3, 5))


def mix(over: str, under: str, share: float) -> tuple[int, int, int]:
    return tuple(round(a * share + b * (1 - share)) for a, b in zip(rgb(over), rgb(under)))


def canvas(height: int, width: int = WIDTH) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    image = Image.new("RGB", (width, height), BG)
    return image, ImageDraw.Draw(image)


def png(image: Image.Image) -> bytes:
    out = io.BytesIO()
    image.save(out, "PNG", optimize=True)
    return out.getvalue()


def hour(h: int) -> str:
    return f"{h % 12 or 12} {'am' if h < 12 else 'pm'}"


def radar(shapes: list[tuple[str, list[float], str, bool]]) -> Image.Image:
    """One corner a measure. The rim is the best on the server. Each shape is (name, shares, color, dashed)."""
    image, draw = canvas(560)
    cx, cy, r = WIDTH // 2, 262, 190

    def points(shares):
        turns = [i / len(MEASURES) * math.tau for i in range(len(MEASURES))]
        return [(cx + math.sin(t) * s * r, cy - math.cos(t) * s * r) for t, s in zip(turns, shares)]

    rim = points([1] * len(MEASURES))
    for ring in (1 / 3, 2 / 3, 1):
        draw.polygon(points([ring] * len(MEASURES)), outline=LINE, width=2)
    for corner, label, m in zip(rim, points([1.12] * len(MEASURES)), MEASURES):
        draw.line([(cx, cy), corner], fill=LINE, width=2)
        side = round(label[0] - cx)
        draw.text(label, m.short, fill=MUTE, font=font(28), anchor="mm" if not side else "lm" if side > 0 else "rm")
    for _, shares, color, dashed in shapes:
        corners = points(shares)
        if not dashed:
            area = Image.new("L", image.size, 0)
            ImageDraw.Draw(area).polygon(corners, fill=56)
            image.paste(Image.new("RGB", image.size, color), mask=area)
        for (x1, y1), (x2, y2) in zip(corners, corners[1:] + corners[:1]):
            if not dashed:
                draw.line([(x1, y1), (x2, y2)], fill=color, width=4)
                continue
            dashes = max(1, int(math.hypot(x2 - x1, y2 - y1) // 9))
            for k in range(0, dashes, 2):
                a, b = k / dashes, min(1, (k + 1) / dashes)
                draw.line([(x1 + (x2 - x1) * a, y1 + (y2 - y1) * a), (x1 + (x2 - x1) * b, y1 + (y2 - y1) * b)], fill=color, width=3)
    for n, (_, shares, color, dashed) in enumerate(shapes):
        for x, y in [] if dashed else points(shares):
            # The second player's markers stand on their point, so the two differ by more than color
            draw.regular_polygon((x, y, 9), 4, rotation=45 * (n % 2), fill=color, outline=BG)
    font_ = font(28)
    widths = [draw.textlength(name, font_) + 78 for name, *_ in shapes]
    x = (WIDTH - sum(widths)) / 2
    for n, ((name, _, color, dashed), width) in enumerate(zip(shapes, widths)):
        if dashed:
            draw.line([(x, 528), (x + 11, 528)], fill=color, width=4)
            draw.line([(x + 17, 528), (x + 28, 528)], fill=color, width=4)
        else:
            draw.regular_polygon((x + 14, 528, 12), 4, rotation=45 * (n % 2), fill=color)
        draw.text((x + 38, 528), name, fill=INK, font=font_, anchor="lm")
        x += width
    return image


def against_everyone(pool: list[dict], me: dict, name: str) -> bytes:
    """The radar beside the server average, over where everyone sits on each measure, with one player marked."""
    top = radar([
        ("Server average", shape(pool, lambda m: average([m.of(p) for p in pool])), MUTE, True),
        (name, shape(pool, lambda m: m.of(me)), INK, False),
    ])
    steps, row, left, right = 24, 62, 250, 700
    image, draw = canvas(top.height + row * len(MEASURES) + 60)
    image.paste(top)
    rows = []
    for m in MEASURES:
        values = [m.of(p) for p in pool]
        low, spread = min(values), max(values) - min(values)

        def place(n, low=low, spread=spread):
            return (n - low) / spread if spread else 0.5

        at = [min(steps - 1, int(place(n) * steps)) for n in values]
        rows.append((m, place(m.of(me)), [sum(math.exp(-(((a - i) / 1.3) ** 2) / 2) for a in at) for i in range(steps)]))
    most = max(h for *_, heat in rows for h in heat)
    cell = (right - left) / steps
    y = top.height + 10
    for m, mine, heat in rows:
        draw.text((left - 20, y + 20), m.name, fill=INK, font=font(26), anchor="rm")
        for i, h in enumerate(heat):
            draw.rectangle([left + i * cell, y, left + (i + 1) * cell - 1, y + 40], fill=mix(HEAT, PANEL, h / most))
        x = left + mine * (right - left)
        draw.rectangle([x - 5, y - 7, x + 5, y + 47], fill="#ffffff", outline=BG, width=2)
        draw.text((right + 24, y + 20), m.say(m.of(me)), fill=INK, font=font(28), anchor="lm")
        draw.text((WIDTH - 20, y + 20), f"{ordinal(place_of(pool, me, m.of))} of {len(pool)}", fill=MUTE, font=font(26), anchor="rm")
        y += row
    draw.text((left, y + 4), "Lowest", fill=MUTE, font=font(24), anchor="lm")
    draw.text((right, y + 4), "Highest", fill=MUTE, font=font(24), anchor="rm")
    return png(image)


def comparison(pool: list[dict], both: list[dict], names: list[str]) -> bytes:
    return png(radar([(names[i], shape(pool, lambda m, p=p: m.of(p)), PAIR[i], False) for i, p in enumerate(both)]))


def form(matches: list[tuple[str, str, int | None]]) -> bytes:
    """How the latest matches ended, up for a win, and one count from each underneath. Each is (result, team, count), oldest first."""
    image, draw = canvas(470)
    column = (WIDTH - 40) / 20
    left = (WIDTH - column * len(matches)) / 2
    most = max([1, *(n or 0 for *_, n in matches)])
    draw.line([(20, 90), (WIDTH - 20, 90)], fill=LINE, width=2)
    for i, (result, team, n) in enumerate(matches):
        x1, x2 = left + i * column + 4, left + (i + 1) * column - 4
        y1, y2 = {"won": (30, 87), "lost": (93, 150), "drew": (80, 100)}[result]
        draw.rounded_rectangle([x1, y1, x2, y2], 4, fill=DRAW if result == "drew" else TEAM[team])
        height = (n or 0) / most * 150
        if height:
            draw.rounded_rectangle([x1, 380 - height, x2, 380], 4, fill="#8b8198", corners=(True, True, False, False))
        said = f"{fixed(n / 1000, 1)}k" if n is not None and n >= 1000 else "-" if n is None else count(n)
        draw.text(((x1 + x2) / 2, 374 - height), said, fill=INK, font=font(22), anchor="mb")
    draw.line([(20, 381), (WIDTH - 20, 381)], fill=LINE, width=2)
    x = 20
    for label, color in [("Playing red", TEAM["red"]), ("Playing blue", TEAM["blue"]), ("Draw", DRAW)]:
        draw.rectangle([x, 424, x + 20, 444], fill=color)
        draw.text((x + 30, 434), label, fill=MUTE, font=font(24), anchor="lm")
        x += 60 + draw.textlength(label, font(24))
    draw.text((WIDTH - 20, 434), "Up is a win, down is a loss", fill=MUTE, font=font(24), anchor="rm")
    return png(image)


def unfolded(stretches: list[Stretch], picked: int) -> bytes:
    """Who was ahead and by how much, a step for each capture: red's lead rises, blue's hangs below. One step is picked out."""
    leads = [s.lead for s in stretches]
    up, down = max(0, *leads, 1), max(0, *(-n for n in leads), 1)
    unit = min(60, 260 / (up + down))
    middle = 30 + up * unit
    image, draw = canvas(int(middle + down * unit + 110))
    end = stretches[-1].at or 1
    # Steps share the width by how long the score stood, and never get too narrow to see
    stood = [(after.at - s.at) / end for s, after in zip(stretches, stretches[1:])] + [0]
    least = min(56, (WIDTH - 40) / (len(stretches) + 1))
    spare = WIDTH - 40 - least * (len(stretches) + 1)
    x = 20 + least + spare * stretches[0].at / end
    edges = []
    for share in stood:
        edges.append(x)
        x += least + spare * share
    edges.append(x)
    draw.line([(20, middle), (WIDTH - 20, middle)], fill=LINE, width=3)
    for i, s in enumerate(stretches):
        x1, x2 = edges[i], edges[i + 1] - 3
        ours = i == picked
        if ours:
            draw.rectangle([x1, 10, x2, image.height - 10], fill="#352e40")
            draw.line([(x1, middle), (x2, middle)], fill=LINE, width=3)
        if s.scorer and s.lead:
            color = TEAM["red" if s.lead > 0 else "blue"]
            top, bottom = sorted((middle, middle - s.lead * unit))
            draw.rectangle([x1, top, x2, bottom], fill=color if ours else mix(color, BG, 0.75))
        if x2 - x1 >= 50 or ours:
            at = min(max((x1 + x2) / 2, 50), WIDTH - 50)
            base = image.height - 78
            draw.text((at, base), f"{s.red}-{s.blue}" if s.scorer else "End", fill=INK, font=font(26), anchor="mm")
            draw.text((at, base + 36), clock(s.at), fill=INK if ours else MUTE, font=font(20), anchor="mm")
    return png(image)


def when_played(grid: list[list[int]]) -> bytes:
    """Match starts by weekday and two-hour block."""
    row, left, cell = 46, 90, (WIDTH - 110) / 12
    image, draw = canvas(row * 7 + 70)
    most = max(1, *(n for r in grid for n in r))
    for i, counts in enumerate(grid):
        y = 16 + i * row
        draw.text((left - 16, y + row / 2), DAYS[i], fill=MUTE, font=font(26), anchor="rm")
        for j, n in enumerate(counts):
            share = 0.12 + n / most * 0.88 if n else 0
            draw.rectangle([left + j * cell, y, left + (j + 1) * cell - 3, y + row - 3], fill=mix(HEAT, PANEL, share))
            if n:
                draw.text((left + (j + 0.5) * cell, y + row / 2), str(n), fill=BG if share > 0.5 else INK, font=font(22), anchor="mm")
    for j in range(0, 12, 3):
        draw.text((left + j * cell, 16 + 7 * row + 20), hour(j * 2), fill=MUTE, font=font(24), anchor="lm")
    return png(image)


@cache
def _sheet() -> Image.Image:
    return Image.open(ASSETS / "cards.png").convert("RGBA")


def card_art(hands: list[list[str]], scale: int = 3) -> bytes | None:
    """The pictures of some cards, a row for each hand. None when there is no picture of any of them."""
    rows = [[BY_ID[c]["slot"] for c in hand if c in BY_ID] for hand in hands]
    if not any(rows):
        return None
    sheet, columns = _sheet(), DATA["columns"]
    w = sheet.width // columns
    h = w * 120 // 84
    out = Image.new("RGBA", (max(map(len, rows)) * (w + 3) * scale, len(rows) * (h + 3) * scale))
    for j, row in enumerate(rows):
        for i, slot in enumerate(row):
            x, y = slot % columns * w, slot // columns * h
            art = sheet.crop((x, y, x + w, y + h)).resize((w * scale, h * scale), Image.Resampling.NEAREST)
            out.paste(art, (i * (w + 3) * scale, j * (h + 3) * scale))
    return png(out)


def bar(share: float, width: int = 10) -> str:
    full = min(width, max(0, half_up(share * width)))
    return "█" * full + "░" * (width - full)
