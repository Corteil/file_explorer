"""Icons, the ring round the edge, and a name that scrolls. Text and colours are in look.py."""
import math

TAU = 2 * math.pi
TRACK = (0.2, 0.2, 0.26)
FOLDER = (1.0, 0.8, 0.2)
FILE = (0.7, 0.8, 1.0)
CARD = (0.4, 0.9, 0.5)
CHIP = (0.3, 0.8, 1.0)

SCROLL_PX_PER_S = 40
SCROLL_PAUSE_MS = 1000   # still at the start and at the end of each pass


def marquee(ctx, s, x, y, avail, ms, rgb):
    """Left-aligned text from x, in the font size that is set, that scrolls when it is wider than avail:
    it waits, slides to show the end, waits, slides back to the start, and so on.
    ms = time since it was shown."""
    ctx.text_align = ctx.LEFT
    ctx.text_baseline = ctx.MIDDLE
    over = ctx.text_width(s) - avail
    if over <= 0:
        ctx.rgb(*rgb).move_to(x, y).text(s)
        return
    slide = int(over * 1000 / SCROLL_PX_PER_S)
    half = slide + SCROLL_PAUSE_MS     # half a pause, the slide, half a pause
    t = ms % (2 * half)
    if t >= half:                      # second half: the same again, end to start
        t = 2 * half - t
    shift = max(0, min(over, over * (t - SCROLL_PAUSE_MS // 2) / slide))
    ctx.save()
    ctx.rectangle(x, y - ctx.font_size, avail, 2 * ctx.font_size)
    ctx.clip()
    ctx.rgb(*rgb).move_to(x - shift, y).text(s)
    ctx.restore()


def ring(ctx, frac, rgb, r=112, width=8):
    """Progress ring round the edge of the display, starting at the top."""
    frac = max(0.0, min(1.0, frac))
    ctx.line_width = width
    ctx.begin_path()
    ctx.rgb(*TRACK).arc(0, 0, r, 0, TAU, 0).stroke()
    if frac > 0:
        ctx.begin_path()
        ctx.rgb(*rgb).arc(0, 0, r, -TAU / 4, -TAU / 4 + TAU * frac, 0).stroke()


# --- small icons, s = half-size in pixels, centred on (cx, cy); hole = the colour behind ---

def folder(ctx, cx, cy, s, rgb, hole=None):
    ctx.rgb(*rgb)
    ctx.rectangle(cx - s, cy - 0.75 * s, 0.9 * s, 0.4 * s).fill()
    ctx.rectangle(cx - s, cy - 0.4 * s, 2 * s, 1.2 * s).fill()


def file(ctx, cx, cy, s, rgb, hole=None):
    ctx.rgb(*rgb)
    ctx.line_width = max(1.5, s / 4)
    ctx.rectangle(cx - 0.7 * s, cy - s, 1.4 * s, 2 * s).stroke()
    for k in (-0.35, 0.05, 0.45):
        ctx.move_to(cx - 0.4 * s, cy + k * s).line_to(cx + 0.4 * s, cy + k * s).stroke()


def card(ctx, cx, cy, s, rgb, hole=None):
    ctx.rgb(*rgb)
    ctx.move_to(cx - 0.7 * s, cy - s).line_to(cx + 0.3 * s, cy - s).line_to(cx + 0.7 * s, cy - 0.6 * s) \
        .line_to(cx + 0.7 * s, cy + s).line_to(cx - 0.7 * s, cy + s).close_path().fill()
    ctx.rgb(*hole or (0, 0, 0))
    for k in (-0.3, 0.0, 0.3):
        ctx.rectangle(cx + k * s - 0.06 * s, cy - 0.85 * s, 0.12 * s, 0.4 * s).fill()


def chip(ctx, cx, cy, s, rgb, hole=None):
    ctx.rgb(*rgb)
    ctx.line_width = max(1.5, s / 4)
    ctx.rectangle(cx - 0.8 * s, cy - 0.5 * s, 1.6 * s, s).stroke()
    for k in (-0.4, 0.0, 0.4):
        ctx.move_to(cx + k * s, cy + 0.5 * s).line_to(cx + k * s, cy + 0.9 * s).stroke()
