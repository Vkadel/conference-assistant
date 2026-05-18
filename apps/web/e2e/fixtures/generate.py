"""Generate the synthetic JPEG fixtures the Playwright suite uploads.

Run once via `uv run python apps/web/e2e/fixtures/generate.py` from the
workspace root. The output JPEGs are committed alongside this script so
the suite doesn't need to regenerate them on every machine — but if
they're lost or you want different content, this is the source of truth.

Images are sized small (~600x400) so each one is ~40KB and Claude vision
calls in the E2E test are cheap. They look like real slides enough that
Claude returns sensible structured output.
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUTPUT_DIR = Path(__file__).parent / "images"
_W, _H = 600, 400
_BG = (245, 245, 248)
_INK = (28, 28, 32)
_ACCENT = (220, 60, 60)
_BLUE = (60, 110, 220)


def _load_font(size: int) -> ImageFont.ImageFont:
    """Pick the first usable system font we find."""
    for candidate in (
        "/System/Library/Fonts/Helvetica.ttc",
        "/Library/Fonts/Arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ):
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size=size)
    return ImageFont.load_default()


def _save(img: Image.Image, name: str) -> None:
    path = OUTPUT_DIR / name
    img.save(path, format="JPEG", quality=80, optimize=True)
    print(f"  wrote {path.relative_to(OUTPUT_DIR.parents[2])} ({path.stat().st_size // 1024} KB)")


def title_slide() -> None:
    """A typical title slide — big title, subtitle, no other content."""
    img = Image.new("RGB", (_W, _H), _BG)
    draw = ImageDraw.Draw(img)
    draw.text((40, 140), "Synthetic Data\nat the Frontier", font=_load_font(46), fill=_INK)
    draw.text((40, 290), "Test Slide 01 · E2E Fixture", font=_load_font(18), fill=(120, 120, 130))
    _save(img, "01-title-slide.jpg")


def bullet_slide() -> None:
    """Title + 4 bullet points slide."""
    img = Image.new("RGB", (_W, _H), _BG)
    draw = ImageDraw.Draw(img)
    draw.text((40, 30), "Three Things We Learned", font=_load_font(32), fill=_INK)
    bullets = [
        "1. Synthetic share crossed 50% in 2024",
        "2. Evals shifted from offline to in-flight",
        "3. Small models took the production load",
    ]
    y = 120
    for line in bullets:
        draw.text((50, y), line, font=_load_font(22), fill=_INK)
        y += 55
    _save(img, "02-bullet-slide.jpg")


def chart_slide() -> None:
    """A slide with a simple line chart so chart_or_diagram fills in."""
    img = Image.new("RGB", (_W, _H), _BG)
    draw = ImageDraw.Draw(img)
    draw.text((40, 20), "Synthetic Data Share, 2022–2026", font=_load_font(24), fill=_INK)
    # axes
    draw.line([(80, 320), (560, 320)], fill=_INK, width=2)
    draw.line([(80, 80), (80, 320)], fill=_INK, width=2)
    # line: 10% → 60% rising
    points = [(80, 290), (200, 250), (320, 200), (440, 140), (560, 100)]
    for i in range(len(points) - 1):
        draw.line([points[i], points[i + 1]], fill=_BLUE, width=4)
    for x, y in points:
        draw.ellipse([(x - 5, y - 5), (x + 5, y + 5)], fill=_BLUE)
    # axis labels
    draw.text((75, 330), "2022", font=_load_font(12), fill=(120, 120, 130))
    draw.text((540, 330), "2026", font=_load_font(12), fill=(120, 120, 130))
    draw.text((40, 200), "%", font=_load_font(14), fill=(120, 120, 130))
    # emphasized callout
    draw.text((350, 175), "crosses 50%\nmid-2024", font=_load_font(16), fill=_ACCENT)
    _save(img, "03-chart-slide.jpg")


def diagram_slide() -> None:
    """A slide with boxes + arrows so the diagram path exercises."""
    img = Image.new("RGB", (_W, _H), _BG)
    draw = ImageDraw.Draw(img)
    draw.text((40, 20), "Eval Loop", font=_load_font(24), fill=_INK)
    # three boxes
    box_a = (60, 150, 200, 230)
    box_b = (240, 150, 380, 230)
    box_c = (420, 150, 560, 230)
    for box in (box_a, box_b, box_c):
        draw.rectangle(box, outline=_INK, width=2, fill=(255, 255, 255))
    draw.text((100, 175), "Generate", font=_load_font(18), fill=_INK)
    draw.text((290, 175), "Evaluate", font=_load_font(18), fill=_INK)
    draw.text((460, 175), "Iterate", font=_load_font(18), fill=_INK)
    # arrows between
    draw.line([(200, 190), (240, 190)], fill=_INK, width=2)
    draw.polygon([(240, 190), (230, 185), (230, 195)], fill=_INK)
    draw.line([(380, 190), (420, 190)], fill=_INK, width=2)
    draw.polygon([(420, 190), (410, 185), (410, 195)], fill=_INK)
    # feedback arrow from C back to A (curved-ish)
    draw.line([(490, 230), (490, 290), (130, 290), (130, 230)], fill=_ACCENT, width=2)
    draw.polygon([(130, 230), (125, 240), (135, 240)], fill=_ACCENT)
    draw.text((250, 295), "feedback", font=_load_font(14), fill=_ACCENT)
    _save(img, "04-diagram-slide.jpg")


def photo_slide() -> None:
    """Plain colored blocks — stands in for a speaker photo / non-slide image."""
    img = Image.new("RGB", (_W, _H), (40, 40, 50))
    draw = ImageDraw.Draw(img)
    # silhouette block
    draw.ellipse([(220, 80), (380, 220)], fill=(200, 180, 160))
    draw.rectangle([(180, 220), (420, 360)], fill=(50, 80, 130))
    draw.text((180, 370), "Speaker · Stage Photo Fixture", font=_load_font(14), fill=(180, 180, 190))
    _save(img, "05-speaker-photo.jpg")


if __name__ == "__main__":
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    print(f"writing fixtures to {OUTPUT_DIR}")
    title_slide()
    bullet_slide()
    chart_slide()
    diagram_slide()
    photo_slide()
    print("done.")
