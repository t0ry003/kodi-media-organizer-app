"""Hand-crafted pure-Python pixel-art logos matching ``assets/icon.svg``.

Two crisp flat-palette resolutions (zero blurry gradients, zero SVG rasterizing):
- ``LOGO_LARGE`` (26x20 px -> 26 cols x 10 rows): full detail for standard/large terminals
- ``LOGO_SMALL`` (20x16 px -> 20 cols x 8 rows): compact detail for shorter terminals

Rendered with a zero-hairline bright-on-dark strategy:
- Identical top/bottom pixels emit a solid space ``[on color] [/]`` (no block glyph).
- Differing pairs always put the *darker* color in the background and the *brighter*
  color in the foreground (using ``▀`` or ``▄``), eliminating bright font-seam leaks.
"""

from __future__ import annotations

_PALETTE: dict[str, str] = {
    ".": "#090e1a",  # screen canvas (transparent outside rounded squircle)
    "B": "#234066",  # squircle rim (top-left cyan-slate)
    "G": "#115e59",  # squircle rim (bottom-right emerald-slate)
    "k": "#0f172a",  # clean flat dark-slate squircle interior
    "d": "#090e1a",  # circular center play badge interior
    "C": "#38bdf8",  # bright sky cyan (top diamond, left link, center ring)
    "c": "#0c4a6e",  # flat dark cyan diamond fill
    "M": "#34d399",  # bright emerald (bottom diamond, right link)
    "m": "#064e3b",  # flat dark emerald diamond fill
    "W": "#ffffff",  # pure white play triangle
}

# High-resolution hand-crafted pixel art: 26x20 pixels -> 26 cols x 10 rows (true visual square)
_GRID_LARGE: tuple[str, ...] = (
    "....BBBBBBBBBBBBBBBBBB....",
    "..BBkkkkkkkkkkkkkkkkkkBB..",
    ".BkkkkkkkkkkCCkkkkkkkkkkB.",
    ".BkkkkkkkkkCccCkkkkkkkkkB.",
    "BkkkkkkkkkCcCCcCkkkkkkkkkB",
    "BkkkkkkkkCccccccCkkkkkkkkB",
    "BkkkCCCCCCkCCCCkMMMMMMkkkB",
    "BkkCCkkkkkCWdddCkkkkkMMkkB",
    "BkCCkkkkkCdWWdddCkkkkkMMkB",
    "BkCkkkkkkCdWWWWdCkkkkkkMkB",
    "GkCkkkkkkCdWWWWdCkkkkkkMkG",
    "GkCCkkkkkCdWWdddCkkkkkMMkG",
    "GkkCCkkkkkCWdddCkkkkkMMkkG",
    "GkkkCCCCCCkCCCCkMMMMMMkkkG",
    "GkkkkkkkkMmmmmmmMkkkkkkkkG",
    "GkkkkkkkkkMmMMmMkkkkkkkkkG",
    ".GkkkkkkkkkMmmMkkkkkkkkkG.",
    ".GkkkkkkkkkkMMkkkkkkkkkkG.",
    "..GGkkkkkkkkkkkkkkkkkkGG..",
    "....GGGGGGGGGGGGGGGGGG....",
)

# Compact hand-crafted pixel art: 20x16 pixels -> 20 cols x 8 rows (true visual square)
_GRID_SMALL: tuple[str, ...] = (
    "...BBBBBBBBBBBBBB...",
    ".BBkkkkkkkkkkkkkkBB.",
    ".BkkkkkkkCCkkkkkkkB.",
    "BkkkkkkkCccCkkkkkkkB",
    "BkkkkkkCccccCkkkkkkB",
    "BkkCCCCkCCCCkMMMMkkB",
    "BkCCkkkCdWddCkkkMMkB",
    "BkCkkkCddWWddCkkkMkB",
    "GkCkkkCddWWWdCkkkMkG",
    "GkCCkkkCdWddCkkkMMkG",
    "GkkCCCCkCCCCkMMMMkkG",
    "GkkkkkkMmmmmMkkkkkkG",
    "GkkkkkkkMmmMkkkkkkkG",
    ".GkkkkkkkMMkkkkkkkG.",
    ".GGkkkkkkkkkkkkkkGG.",
    "...GGGGGGGGGGGGGG...",
)


def _luma(hex_col: str) -> float:
    return (
        0.299 * int(hex_col[1:3], 16)
        + 0.587 * int(hex_col[3:5], 16)
        + 0.114 * int(hex_col[5:7], 16)
    )


def render_grid(grid: tuple[str, ...]) -> str:
    """Convert an even-row flat pixel grid into zero-hairline Rich markup."""
    width = len(grid[0])
    assert len(grid) % 2 == 0 and all(len(r) == width for r in grid)
    lines: list[str] = []
    for y in range(0, len(grid), 2):
        cells: list[str] = []
        for t_ch, b_ch in zip(grid[y], grid[y + 1]):
            t, b = _PALETTE[t_ch], _PALETTE[b_ch]
            if t == b:
                cells.append(f"[on {t}] [/]")
            elif _luma(t) >= _luma(b):
                cells.append(f"[{t} on {b}]▀[/]")
            else:
                cells.append(f"[{b} on {t}]▄[/]")
        lines.append("".join(cells))
    return "\n".join(lines)


LOGO_LARGE = render_grid(_GRID_LARGE)
LOGO_SMALL = render_grid(_GRID_SMALL)


def select_logo(terminal_height: int) -> str:
    """Return high-res ``LOGO_LARGE`` (10 rows) when room allows, else ``LOGO_SMALL`` (8 rows)."""
    return LOGO_LARGE if terminal_height >= 41 else LOGO_SMALL
