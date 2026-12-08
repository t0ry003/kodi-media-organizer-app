"""High-resolution Unicode Braille renderer of ``assets/icon.svg`` for the TUI.

Each character cell holds a 2x4 Braille dot matrix (8 sub-pixels per cell) drawn
strictly in foreground color over the card background — giving 1,000–1,920 sub-pixels
of crisp, curved detail with zero half-block hairline seams in any macOS or Windows
terminal, and smooth automatic resizing across terminal heights.
"""

from __future__ import annotations

import math

# Standard Unicode Braille (U+2800) sub-pixel dot bit masks: (dx, dy) -> bit
_BRAILLE_BITS: tuple[tuple[int, int, int], ...] = (
    (0, 0, 0x01),
    (0, 1, 0x02),
    (0, 2, 0x04),
    (1, 0, 0x08),
    (1, 1, 0x10),
    (1, 2, 0x20),
    (0, 3, 0x40),
    (1, 3, 0x80),
)

_PRIORITY: dict[str, int] = {
    "#ffffff": 5,  # center play triangle
    "#38bdf8": 4,  # sky cyan (left link, top diamond, center ring)
    "#34d399": 4,  # emerald (right link, bottom diamond)
    "#3b82f6": 2,  # squircle top-left rim
    "#2dd4bf": 2,  # squircle bottom-right rim
    "#334155": 1,  # squircle mid rim
}

_CACHE: dict[tuple[int, int], str] = {}


def _sd_rrect(px: float, py: float, cx: float, cy: float, hx: float, hy: float, r: float) -> float:
    dx = abs(px - cx) - (hx - r)
    dy = abs(py - cy) - (hy - r)
    return math.hypot(max(dx, 0.0), max(dy, 0.0)) + min(max(dx, dy), 0.0) - r


def _sd_diamond(px: float, py: float, cx: float, cy: float, r: float) -> float:
    return (abs(px - cx) + abs(py - cy) - r) / 1.4142135623730951


def _in_tri(
    px: float, py: float,
    ax: float, ay: float, bx: float, by: float, cx: float, cy: float,
) -> bool:
    d1 = (px - cx) * (ay - cy) - (ax - cx) * (py - cy)
    d2 = (px - ax) * (by - ay) - (bx - ax) * (py - ay)
    d3 = (px - bx) * (cy - by) - (cx - bx) * (py - by)
    return not ((d1 < 0 or d2 < 0 or d3 < 0) and (d1 > 0 or d2 > 0 or d3 > 0))


def _sample(x: float, y: float) -> tuple[bool, str]:
    """Sample ``assets/icon.svg`` geometry in its 256x256 viewBox."""
    d_sq = _sd_rrect(x, y, 128.0, 128.0, 120.0, 120.0, 54.0)
    if -6.5 <= d_sq <= 2.0:
        t = (x + y) / 512.0
        if t < 0.36:
            return True, "#3b82f6"
        if t > 0.64:
            return True, "#2dd4bf"
        return True, "#334155"
    if d_sq > 2.0:
        return False, ""

    # Center circular play badge + pure-white play triangle
    d_c = math.hypot(x - 128.0, y - 128.0)
    if d_c <= 30.5:
        if _in_tri(x, y, 118.0, 110.0, 147.0, 128.0, 118.0, 146.0):
            return True, "#ffffff"
        if d_c >= 23.0:
            return True, "#38bdf8"
        return False, ""

    # Interlocking rounded hardlink rings (left sky-cyan, right emerald)
    if abs(_sd_rrect(x, y, 86.0, 128.0, 40.0, 26.0, 26.0)) <= 7.5:
        return True, "#38bdf8"
    if abs(_sd_rrect(x, y, 170.0, 128.0, 40.0, 26.0, 26.0)) <= 7.5:
        return True, "#34d399"

    # Top cyan diamond + dot
    if abs(_sd_diamond(x, y, 128.0, 76.0, 38.0)) <= 5.0 or math.hypot(x - 128.0, y - 58.0) <= 6.5:
        return True, "#38bdf8"

    # Bottom emerald diamond + dot
    if abs(_sd_diamond(x, y, 128.0, 180.0, 38.0)) <= 5.0 or math.hypot(x - 128.0, y - 198.0) <= 6.5:
        return True, "#34d399"

    return False, ""


def render_braille_logo(cols: int = 22, rows: int = 9) -> str:
    """Render ``assets/icon.svg`` as crisp colored Braille art (``cols*2`` x ``rows*4`` dots)."""
    key = (cols, rows)
    if key in _CACHE:
        return _CACHE[key]

    w, h = cols * 2.0, rows * 4.0
    lines: list[str] = []
    for cy in range(rows):
        row_out: list[str] = []
        for cx in range(cols):
            mask = 0
            best_col = ""
            best_p = -1
            for dx, dy, bit in _BRAILLE_BITS:
                u = (cx * 2 + dx + 0.5) * (256.0 / w)
                v = (cy * 4 + dy + 0.5) * (256.0 / h)
                on, col = _sample(u, v)
                if on:
                    mask |= bit
                    p = _PRIORITY.get(col, 0)
                    if p > best_p:
                        best_p = p
                        best_col = col
            if mask:
                row_out.append(f"[{best_col}]{chr(0x2800 + mask)}[/]")
            else:
                row_out.append(" ")
        lines.append("".join(row_out))

    result = "\n".join(lines)
    _CACHE[key] = result
    return result


def select_logo(terminal_height: int) -> str:
    """Automatically pick the sharpest square Braille resolution for the terminal height."""
    if terminal_height >= 45:
        return render_braille_logo(24, 10)  # 48x40 sub-pixels
    if terminal_height >= 43:
        return render_braille_logo(22, 9)   # 44x36 sub-pixels
    if terminal_height >= 41:
        return render_braille_logo(20, 8)   # 40x32 sub-pixels
    return render_braille_logo(18, 7)       # 36x28 sub-pixels
