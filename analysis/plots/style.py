"""
Shared look of the figures in analysis/plots/: --style poster (default) or report (IEEE paper). From the data of
reproducibility/submitted-poster/ the poster PNGs are the submitted ones byte for byte.

A Style holds what is the same in every figure (colours by role, fonts, output rules); sizes, canvas and margins stay
in each script.
"""

from __future__ import annotations

import re
import shutil
from dataclasses import dataclass, replace
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

# IEEEtran \columnwidth and \textwidth, in inches
IEEE_WIDTH = {"column": 3.5, "page": 7.16}


@dataclass(frozen=True)
class Style:
    name: str
    font: str                   # --font overrides it
    font_fallbacks: tuple
    need_bold: bool             # the poster is all bold
    bold: str                   # weight of titles, axis labels and value labels
    ink: str
    muted: str                  # secondary text, tick labels
    spine: str
    grid: str | None            # None: no grid
    execution: str              # also server execution (H4)
    barrier: str
    wall: str
    client: str
    mixed84: str
    same84: str
    bal82: str
    seq: str
    header: str                 # mapping headers of H4
    separator: str              # line between the two mappings of H4
    bar_edge: dict              # {}: no outline
    transparent: bool
    formats: tuple
    png_dpi: int | None         # None: the dpi of the canvas

    @property
    def poster(self) -> bool:
        return self.name == "poster"


POSTER = Style(
    name="poster",
    font="Inter",
    font_fallbacks=("Helvetica", "Arial", "DejaVu Sans"),
    need_bold=True,
    bold="bold",
    ink="#14213D",
    muted="#4A5A70",
    spine="#5b6275",
    grid="#E6E8EE",
    execution="#0B3C6F",
    barrier="#F08A24",
    wall="#0E7490",
    client="#6BAED6",
    mixed84="#9AA5B1",
    same84="#6BAED6",
    bal82="#2171B5",
    seq="#4A5A70",
    header="#2171B5",
    separator="#C5D0DC",
    bar_edge={},
    transparent=True,
    formats=("svg", "pdf", "png"),
    png_dpi=None,
)

# Every pair of colours a figure puts side by side is colour-blind safe and stays apart in grey
REPORT = Style(
    name="report",
    font="Times New Roman",
    font_fallbacks=("Times", "STIXGeneral", "serif"),
    need_bold=False,
    bold="normal",
    ink="#000000",
    muted="#333333",
    spine="#000000",
    grid=None,
    execution="#1F3A5F",
    barrier="#C97D3E",
    wall="#7A1F2B",
    client="#5A7FA8",
    mixed84="#C8C8C8",
    same84="#5A7FA8",
    bal82="#1F3A5F",
    seq="#8C8C8C",
    header="#000000",
    separator="#999999",
    bar_edge={"edgecolor": "#333333", "linewidth": 0.4},
    transparent=False,
    formats=("svg", "pdf", "png"),
    png_dpi=300,
)

STYLES = {"poster": POSTER, "report": REPORT}

# Report only: figures whose colours do not mean execution and barrier
EVENT_COLOURS = {"llc": "#4D4D4D", "hitm": "#BDBDBD"}
WORKLOAD_COLOURS = {"ws": "#4D4D4D", "dc": "#BDBDBD"}

CONFIG_LABELS = {
    "poster": {
        "8:8": "8:8\nBaseline",
        "8:4": "Mixed 8:4\n(S+C)",
        "8:4-packed": "Same Role 8:4\n(S+S)",
        "8:2": "Balanced 8:2\n(2S+2C)",
        "seq": "8:1\n(seq)",
    },
    "report": {
        "8:8": "8:8\nBaseline",
        "8:4": "8:4\nMixed\n(S+C)",
        "8:4-packed": "8:4\nSame Role\n(S+S)",
        "8:2": "8:2\nBalanced\n(2S+2C)",
        "seq": "8:1\n(seq)",
    },
}

REPORT_RC = {
    "font.size": 8,
    "axes.titlesize": 8,
    "axes.labelsize": 8,
    "xtick.labelsize": 7,
    "ytick.labelsize": 7,
    "legend.fontsize": 7,
    "axes.linewidth": 0.6,
    "xtick.major.width": 0.6,
    "ytick.major.width": 0.6,
    "lines.linewidth": 1.0,
    "mathtext.fontset": "stix",
    "legend.frameon": False,
    "legend.handlelength": 1.6,
    "legend.handletextpad": 0.5,
    "legend.columnspacing": 1.4,
    "hatch.linewidth": 0.5,
}


def add_style_args(ap) -> None:
    ap.add_argument("--style", choices=tuple(STYLES), default="poster",
                    help="poster (default): the poster figure; report: IEEE paper figure (default folder "
                         "analysis-results/<name of --runs>/report)")
    ap.add_argument("--font", help="font family (default Inter for the poster, Times New Roman for the report)")
    ap.add_argument("--width", choices=tuple(IEEE_WIDTH),
                    help="report only: one IEEE column (3.5 in) or the whole page (7.16 in); default per figure")
    ap.add_argument("--height", type=float, help="report only: height in inches (default per figure)")


def get_style(name: str, **poster_overrides) -> Style:
    st = STYLES[name]
    return replace(st, **poster_overrides) if st.poster and poster_overrides else st


def pick_font(wanted: str, st: Style = POSTER) -> str:
    faces = font_manager.fontManager.ttflist
    names = {f.name for f in faces if f.weight >= 600} if st.need_bold else {f.name for f in faces}
    for name in (wanted, *st.font_fallbacks):
        if name in names:
            if name != wanted:
                print(f"Font {wanted}: not installed{' with a bold face' if st.need_bold else ''}, using {name}")
            return name
    return "sans-serif" if st.poster else "serif"


def apply_rc(st: Style, font: str | None, outline_text: bool = False) -> None:
    if not st.poster:
        plt.rcParams.update(REPORT_RC)
    plt.rcParams.update({
        "font.family": pick_font(font or st.font, st),
        "text.color": st.ink,
        "pdf.fonttype": 42,
        "svg.fonttype": "path" if outline_text else "none",
    })
    if not st.poster:
        plt.rcParams.update({"axes.labelcolor": st.ink, "xtick.color": st.ink, "ytick.color": st.ink,
                             "axes.edgecolor": st.spine})


def default_out(args) -> str:
    # report/: the two styles do not overwrite each other
    return "" if args.style == "poster" else "report"


def out_dir(out: str) -> Path:
    folder = Path(out)
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def save_data(out: Path, files: dict) -> None:
    data = (out / "data").resolve()
    for name, src in files.items():
        src, dest = Path(src), out / "data" / name
        if src.resolve().is_relative_to(data):  # figure drawn from its own data/
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)


def report_figsize(args, width: str | None, height: float | None) -> tuple[float, float] | None:
    if width is None:
        return None
    return IEEE_WIDTH[args.width or width], args.height or height


def new_figure(st: Style, ncols: int, *, px: tuple | None = None, dpi: int = 200, size: tuple | None = None,
               **kw):
    if st.poster:
        fig, axes = plt.subplots(1, ncols, figsize=(px[0] / dpi, px[1] / dpi), dpi=dpi, **kw)
    else:
        fig, axes = plt.subplots(1, ncols, figsize=size, layout="constrained", **kw)
    return fig, list(axes.ravel()) if hasattr(axes, "ravel") else [axes]


def _num(v: float) -> str:
    return str(int(v)) if float(v).is_integer() else str(v)


def svg_px(svg_path: Path, px_w: float, px_h: float, family: str | None = None, weight: str | None = None) -> None:
    """Set the pixel size of the root <svg> (keeping Matplotlib's viewBox) and, if given, the font of every text."""
    text = svg_path.read_text(encoding="utf-8")
    text = re.sub(r'(<svg\b[^>]*?)\bwidth="[^"]+"', rf'\1width="{_num(px_w)}px"', text, count=1)
    text = re.sub(r'(<svg\b[^>]*?)\bheight="[^"]+"', rf'\1height="{_num(px_h)}px"', text, count=1)
    if family:
        text = re.sub(r"font-family:\s*'[^']+'", f"font-family: '{family}'", text)
        if weight:
            text = re.sub(r"font-weight:\s*\d+", f"font-weight: {weight}", text)
            text = re.sub(r'<text style="', f'<text font-family="{family}" font-weight="{weight}" style="', text)
        else:
            text = re.sub(r'<text style="', f'<text font-family="{family}" style="', text)
    svg_path.write_text(text, encoding="utf-8")


def save(fig, out: Path, stem: str, st: Style, *, dpi: int = 200, px: tuple | None = None,
         svg_font: str | None = None) -> list[Path]:
    paths = []
    for ext in st.formats:
        path = out / f"{stem}.{ext}"
        fig.savefig(path, dpi=st.png_dpi or dpi, transparent=st.transparent)
        paths.append(path)
    plt.close(fig)
    if st.poster:
        svg_px(out / f"{stem}.svg", px[0], px[1], svg_font)
    return paths


def save_poster_legend(out: Path, stem: str, handles: list, st: Style, font: str | None, outline_text: bool,
                       px_height: int, figsize: tuple, **legend_kw) -> None:
    apply_rc(st, font, outline_text)
    fig_leg = plt.figure(figsize=figsize)
    fig_leg.legend(handles=handles, loc="center", frameon=False, prop={"size": 12, "weight": "semibold"}, **legend_kw)
    svg_path = out / f"{stem}_legend.svg"
    for ext in ("svg", "pdf", "png"):
        fig_leg.savefig(out / f"{stem}_legend.{ext}", dpi=200, bbox_inches="tight", pad_inches=0.05, transparent=True)
    plt.close(fig_leg)

    m = re.search(r'viewBox="0 0 ([0-9.]+) ([0-9.]+)"', svg_path.read_text(encoding="utf-8"))
    px_w = round(px_height * float(m.group(1)) / float(m.group(2)), 2) if m else 1000
    svg_px(svg_path, px_w, px_height, "IBM Plex Sans", "600")


def _luminance(color: str) -> float:
    """WCAG relative luminance of a colour."""
    from matplotlib.colors import to_rgb
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in to_rgb(color)]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def text_on(fill: str, st: Style) -> str:
    lf = _luminance(fill)
    on_white = 1.05 / (lf + 0.05)
    on_ink = (max(lf, _luminance(st.ink)) + 0.05) / (min(lf, _luminance(st.ink)) + 0.05)
    return "white" if on_white >= on_ink else st.ink


def patch(color: str, label: str, st: Style) -> Patch:
    return Patch(facecolor=color, label=label, **st.bar_edge) if st.bar_edge else Patch(color=color, label=label)


def reference_line(label: str, st: Style) -> Line2D:
    return Line2D([0], [0], color=st.muted, linewidth=0.8, linestyle="--", label=label)


def report_legend(fig, handles: list, ncol: int | None = None) -> None:
    """The legend of every report figure: one row above the panels, in the same file."""
    fig.legend(handles=handles, loc="outside upper center", ncol=ncol or len(handles), frameon=False)


def style_spines(ax, st: Style, width: float, left: bool = True) -> None:
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(st.spine)
        ax.spines[side].set_linewidth(width)
    if not left:
        ax.spines["left"].set_visible(False)
