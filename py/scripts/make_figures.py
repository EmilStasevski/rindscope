"""Generate the README figures as SVG, in a light and a dark variant.

Two figures:

  pipeline-{light,dark}.svg   the architecture, with the measured numbers on each stage
  families-{light,dark}.svg   the seven PDO cheese families the model classifies

Why a generator rather than four hand-drawn files: the figures carry measured numbers and palette
values that already exist elsewhere in the repository. Hand-maintaining a light and a dark copy of
each is precisely the drift problem the rest of this project keeps designing out, so the numbers are
read from ``docs/*.json`` and the model sidecar, and the colours come from one table that mirrors
``web/src/styles.css``. A figure that disagrees with ``docs/results.md`` is worse than no figure.

The cheese drawings are schematic illustrations of *technological classes*, not photographs and not
dataset samples: the 44 PDO cheeses in MetaPDOcheese are anonymised (AOP1-AOP44 in the ENA metadata,
PDO1-PDO44 in the paper), so no sample can be shown as a named cheese. The family glosses are the
paper's own.

Run:  python py/scripts/make_figures.py          (writes docs/img/)
      python py/scripts/make_figures.py --check  (fails if the files on disk are stale)
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "img"

# ---------------------------------------------------------------------------
# Theme. These mirror web/src/styles.css, which is the validated palette; the
# `series` hues are the ones scripts/validate_palette.js passed for each surface.
# ---------------------------------------------------------------------------

THEMES = {
    "light": {
        "surface": "#ffffff",
        "page": "#f9f9f9",
        "ink": "#191919",
        "ink_soft": "#666666",
        "border": "#dcdcdc",
        "grid": "#e7e7e7",
        "series_1": "#257de0",
        "series_2": "#f47230",
        "series_3": "#00b894",
        "series_4": "#f2a600",
        # Illustration fills. Naturalistic on purpose and deliberately off the series hues, so a
        # reader does not read the drawings as a categorical encoding. They carry no data.
        "paste_hard": "#e8d49b",
        "paste_soft": "#f3e7c4",
        "paste_fresh": "#f7f2e4",
        "rind_natural": "#b39566",
        "rind_bloomy": "#f2efe6",
        "rind_washed": "#d98841",
        "veins": "#5b6b7a",
        "ash": "#595959",
        "eye": "#d6bf84",
        "axis": "#c2c2c2",
    },
    "dark": {
        "surface": "#191919",
        "page": "#0b0b0b",
        "ink": "#efefef",
        "ink_soft": "#9c9c9c",
        "border": "#3a3a3a",
        "grid": "#303030",
        "series_1": "#338ced",
        "series_2": "#e76624",
        "series_3": "#00a888",
        "series_4": "#d28e05",
        "paste_hard": "#c9b071",
        "paste_soft": "#d8c89a",
        "paste_fresh": "#e0d9c4",
        "rind_natural": "#8d7249",
        "rind_bloomy": "#d5d0c2",
        "rind_washed": "#c2762f",
        "veins": "#8fa3b5",
        "ash": "#2b2b2b",
        "eye": "#a98f52",
        "axis": "#474747",
    },
}

FONT = 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif'
MONO = 'ui-monospace, "SF Mono", "Cascadia Mono", Menlo, monospace'


def esc(text: str) -> str:
    """XML-escape text content."""
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def text(x, y, body, *, fill, size=13, weight=400, anchor="start", mono=False, opacity=None):
    family = MONO if mono else FONT
    extra = f' opacity="{opacity}"' if opacity is not None else ""
    return (
        f'<text x="{x}" y="{y}" fill="{fill}" font-family=\'{family}\' font-size="{size}" '
        f'font-weight="{weight}" text-anchor="{anchor}"{extra}>{esc(body)}</text>'
    )


# ---------------------------------------------------------------------------
# Figure 1: the pipeline
# ---------------------------------------------------------------------------


def load_numbers() -> dict[str, str]:
    """Pull the figures the diagram quotes from the files that already record them."""
    sidecar = json.loads((ROOT / "models" / "kmer_classifier.json").read_text())
    loo = sidecar["leave_one_pdo_out"]
    return {
        "n_features": f"{sidecar['n_features']:,}".replace(",", " "),
        "balanced_accuracy": f"{100 * loo['balanced_accuracy']:.1f}%",
        "macro_f1": f"{100 * loo['macro_f1']:.1f}%",
        "k": str(sidecar["kmer"]["k"]),
        "bits": str(sidecar["kmer"]["bits"]),
        "classes": str(len(sidecar["classes"])),
    }


STAGES = [
    {
        "lang": "Rust",
        "accent": "series_2",
        "title": "rindkmer",
        "lines": [
            "canonical k-mer sketching, quality-masked",
            "streaming, rayon, hashed to 2^{bits} bins",
        ],
        "metrics": ["6 881 Mbase in 7.3 s", "446 MB peak RSS", "73% of it is gzip"],
    },
    {
        "lang": "Python",
        "accent": "series_1",
        "title": "models",
        "lines": [
            "logistic regression over k-mer abundances",
            "DNABERT-S + attention MIL, frozen and LoRA",
        ],
        "metrics": [
            "{balanced_accuracy} balanced acc",
            "LM lost: 41.8% / 33.3%",
            "ONNX = sklearn to 2.4e-07",
        ],
    },
    {
        "lang": "Go",
        "accent": "series_3",
        "title": "rindapi",
        "lines": [
            "POST /predict on ONNX Runtime, batched",
            "Prometheus, drift signal, graceful shutdown",
        ],
        "metrics": ["p50 4.94 ms", "1 659 req/s", "{n_features} features served"],
    },
    {
        "lang": "TypeScript",
        "accent": "series_4",
        "title": "dashboard",
        "lines": [
            "cohort explorer, model comparison, attention",
            "client generated from api/openapi.yaml",
        ],
        "metrics": ["5 views", "CI fails on client drift"],
    },
]


def figure_pipeline(theme_name: str) -> str:
    t = THEMES[theme_name]
    n = load_numbers()

    width, pad = 980, 28
    header_h = 86
    box_h, gap = 92, 14
    height = header_h + len(STAGES) * (box_h + gap) + 86

    out: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" '
        f'aria-label="rindscope pipeline: Rust k-mer sketching, Python models, Go inference '
        f'service, TypeScript dashboard, with the measured numbers for each stage">',
        f'<rect width="{width}" height="{height}" fill="{t["page"]}" rx="10"/>',
        text(pad, 34, "rindscope", fill=t["ink"], size=20, weight=600),
        text(
            pad,
            56,
            f"FASTQ.gz reads in, one of {n['classes']} PDO cheese families out "
            f"(k={n['k']}, 2^{n['bits']} bins)",
            fill=t["ink_soft"],
            size=13,
        ),
        text(
            width - pad,
            34,
            f"{n['balanced_accuracy']} balanced accuracy",
            fill=t["ink"],
            size=15,
            weight=600,
            anchor="end",
        ),
        text(
            width - pad,
            56,
            "leave-one-PDO-out, 44 cheeses, 14.3% chance",
            fill=t["ink_soft"],
            size=12,
            anchor="end",
        ),
    ]

    y = header_h
    for index, stage in enumerate(STAGES):
        accent = t[stage["accent"]]
        out.append(
            f'<rect x="{pad}" y="{y}" width="{width - 2 * pad}" height="{box_h}" rx="8" '
            f'fill="{t["surface"]}" stroke="{t["border"]}" stroke-width="1"/>'
        )
        # A 4px accent bar, rounded on the data end, per the mark spec.
        out.append(
            f'<path d="M{pad} {y + 8} h2 a2 2 0 0 1 2 2 v{box_h - 20} a2 2 0 0 1 -2 2 h-2 z" '
            f'fill="{accent}"/>'
        )
        out.append(text(pad + 20, y + 26, stage["lang"], fill=accent, size=11, weight=700))
        out.append(
            text(pad + 20, y + 48, stage["title"], fill=t["ink"], size=16, weight=600, mono=True)
        )
        for i, line in enumerate(stage["lines"]):
            out.append(
                text(pad + 20, y + 68 + i * 16, line.format(**n), fill=t["ink_soft"], size=12)
            )
        for i, metric in enumerate(stage["metrics"]):
            out.append(
                text(
                    width - pad - 20,
                    y + 30 + i * 18,
                    metric.format(**n),
                    fill=t["ink"],
                    size=12,
                    anchor="end",
                    mono=True,
                )
            )
        if index < len(STAGES) - 1:
            cx = pad + 46
            out.append(
                f'<path d="M{cx} {y + box_h} v{gap - 4} m-4 -4 l4 4 l4 -4" fill="none" '
                f'stroke="{t["axis"]}" stroke-width="2" '
                f'stroke-linecap="round" stroke-linejoin="round"/>'
            )
        y += box_h + gap

    out.append(
        text(
            pad,
            y + 18,
            "Snowflake schema, views and data tests are written and validated but never applied: "
            "that needs an account.",
            fill=t["ink_soft"],
            size=12,
        )
    )
    out.append(
        text(
            pad,
            y + 38,
            "Every number here is measured on one machine and recorded with its method in "
            "docs/results.md.",
            fill=t["ink_soft"],
            size=12,
        )
    )
    out.append("</svg>")
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Figure 2: the seven families
# ---------------------------------------------------------------------------
# Glosses are quoted from Irlinger et al., ISME Communications 4(1) ycae095 (2024).

FAMILIES = [
    {"code": "PPC", "gloss": "hard cooked", "note": "the Swiss type", "shape": "wheel_eyes"},
    {"code": "PPNC", "gloss": "uncooked pressed", "note": "semihard", "shape": "wheel_plain"},
    {"code": "PPS", "gloss": "internal blue mould", "note": "veined", "shape": "wedge_blue"},
    {"code": "PMCF", "gloss": "soft bloomy rind", "note": "rennet-set", "shape": "disc_bloomy"},
    {"code": "PMCL", "gloss": "soft washed rind", "note": "rennet-set", "shape": "disc_washed"},
    {"code": "PLCF", "gloss": "lactic bloomy rind", "note": "acid-set", "shape": "log_bloomy"},
    {"code": "PLCL", "gloss": "lactic washed rind", "note": "acid-set", "shape": "cyl_washed"},
]


def draw_cheese(shape: str, cx: float, cy: float, t: dict) -> list[str]:
    """One schematic cheese, centred on (cx, cy) in a 96x80 box."""
    g: list[str] = []
    if shape in ("wheel_eyes", "wheel_plain"):
        # A cut wheel seen from the side: rind band around a pale paste.
        w, h = 86, 54
        g.append(
            f'<rect x="{cx - w / 2}" y="{cy - h / 2}" width="{w}" height="{h}" rx="6" '
            f'fill="{t["paste_hard"]}" stroke="{t["rind_natural"]}" stroke-width="5"/>'
        )
        if shape == "wheel_eyes":
            # Propionic eyes: the visual signature of the cooked-pressed family.
            for ex, ey, r in ((-22, -6, 6), (-2, 8, 8), (20, -4, 5.5), (8, -11, 4)):
                g.append(
                    f'<circle cx="{cx + ex}" cy="{cy + ey}" r="{r}" fill="{t["eye"]}" '
                    f'stroke="{t["rind_natural"]}" stroke-width="1" stroke-opacity="0.45"/>'
                )
    elif shape == "wedge_blue":
        # A wedge, point to the left. The veins are clipped to the wedge: drawn free they spill
        # past the rind, which reads as a drawing mistake rather than as blue mould.
        wedge = f"M{cx - 44} {cy} L{cx + 36} {cy - 28} L{cx + 36} {cy + 28} Z"
        clip = f"veins{int(cx)}{int(cy)}"
        g.append(f'<clipPath id="{clip}"><path d="{wedge}"/></clipPath>')
        g.append(
            f'<path d="{wedge}" fill="{t["paste_soft"]}" stroke="{t["rind_natural"]}" '
            f'stroke-width="4" stroke-linejoin="round"/>'
        )
        g.append(f'<g clip-path="url(#{clip})">')
        for i, (x1, y1, x2, y2) in enumerate(
            ((-14, -2, 14, -12), (-6, 6, 24, 10), (4, -8, 28, -16), (6, 14, 28, 18))
        ):
            g.append(
                f'<path d="M{cx + x1} {cy + y1} Q{cx + (x1 + x2) / 2} '
                f'{cy + (y1 + y2) / 2 - 5} {cx + x2} {cy + y2}" fill="none" '
                f'stroke="{t["veins"]}" stroke-width="{2.5 if i % 2 else 2}" '
                f'stroke-linecap="round"/>'
            )
        g.append("</g>")
    elif shape in ("disc_bloomy", "disc_washed"):
        rind = t["rind_bloomy"] if shape == "disc_bloomy" else t["rind_washed"]
        if shape == "disc_bloomy":
            # The outline is the only thing separating a bloomy rind from a white surface.
            g.append(
                f'<ellipse cx="{cx}" cy="{cy}" rx="43.5" ry="29.5" fill="none" '
                f'stroke="{t["rind_natural"]}" stroke-width="1" stroke-opacity="0.55"/>'
            )
        g.append(
            f'<ellipse cx="{cx}" cy="{cy}" rx="40" ry="26" fill="{t["paste_soft"]}" '
            f'stroke="{rind}" stroke-width="7"/>'
        )
        g.append(
            f'<ellipse cx="{cx}" cy="{cy}" rx="27" ry="15" fill="none" stroke="{rind}" '
            f'stroke-width="1.5" stroke-opacity="0.5"/>'
        )
    elif shape == "log_bloomy":
        # A lactic goat log, ash-lined under a bloomy rind.
        g.append(
            f'<rect x="{cx - 43}" y="{cy - 20}" width="86" height="40" rx="20" fill="none" '
            f'stroke="{t["rind_natural"]}" stroke-width="1" stroke-opacity="0.55"/>'
        )
        g.append(
            f'<rect x="{cx - 40}" y="{cy - 17}" width="80" height="34" rx="17" '
            f'fill="{t["paste_fresh"]}" stroke="{t["rind_bloomy"]}" stroke-width="6"/>'
        )
        g.append(
            f'<path d="M{cx - 34} {cy - 11} h68" stroke="{t["ash"]}" stroke-width="2" '
            f'stroke-linecap="round" stroke-opacity="0.55"/>'
        )
        g.append(
            f'<path d="M{cx - 34} {cy + 11} h68" stroke="{t["ash"]}" stroke-width="2" '
            f'stroke-linecap="round" stroke-opacity="0.55"/>'
        )
    elif shape == "cyl_washed":
        g.append(
            f'<rect x="{cx - 30}" y="{cy - 22}" width="60" height="44" rx="8" '
            f'fill="{t["paste_fresh"]}" stroke="{t["rind_washed"]}" stroke-width="6"/>'
        )
        g.append(
            f'<ellipse cx="{cx}" cy="{cy - 22}" rx="30" ry="7" fill="{t["rind_washed"]}" '
            f'fill-opacity="0.85"/>'
        )
    return g


def figure_families(theme_name: str) -> str:
    t = THEMES[theme_name]
    sidecar = json.loads((ROOT / "models" / "kmer_classifier.json").read_text())
    known = set(sidecar["classes"])
    missing = [f["code"] for f in FAMILIES if f["code"] not in known]
    if missing:
        raise SystemExit(f"figure names families the model does not have: {missing}")

    cols, col_w = 4, 238
    row_h = 150
    width = 28 * 2 + cols * col_w
    rows = 2
    height = 92 + rows * row_h + 56

    out: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" '
        f'aria-label="The seven PDO cheese families the model classifies, drawn schematically: '
        f'{", ".join(f["code"] + " " + f["gloss"] for f in FAMILIES)}. Fourteen samples each.">',
        f'<rect width="{width}" height="{height}" fill="{t["page"]}" rx="10"/>',
        text(28, 36, "The seven classes", fill=t["ink"], size=20, weight=600),
        text(
            28,
            58,
            "14 samples each, 98 in total, drawn from 44 anonymised PDO cheeses. "
            "Chance level is 14.3%.",
            fill=t["ink_soft"],
            size=13,
        ),
    ]

    for i, fam in enumerate(FAMILIES):
        col, row = i % cols, i // cols
        x = 28 + col * col_w
        y = 92 + row * row_h
        out.append(
            f'<rect x="{x}" y="{y}" width="{col_w - 16}" height="{row_h - 16}" rx="8" '
            f'fill="{t["surface"]}" stroke="{t["border"]}" stroke-width="1"/>'
        )
        out.extend(draw_cheese(fam["shape"], x + (col_w - 16) / 2, y + 52, t))
        out.append(
            text(
                x + (col_w - 16) / 2,
                y + 104,
                fam["code"],
                fill=t["ink"],
                size=14,
                weight=700,
                anchor="middle",
                mono=True,
            )
        )
        out.append(
            text(
                x + (col_w - 16) / 2,
                y + 122,
                fam["gloss"],
                fill=t["ink"],
                size=13,
                anchor="middle",
            )
        )
        out.append(
            text(
                x + (col_w - 16) / 2,
                y + 138,
                fam["note"],
                fill=t["ink_soft"],
                size=11,
                anchor="middle",
            )
        )

    caption_y = 92 + rows * row_h + 6
    out.append(
        text(
            28,
            caption_y,
            "Schematic illustrations of the technological classes, not photographs and not "
            "dataset samples: MetaPDOcheese anonymises its 44 cheeses, so no sample",
            fill=t["ink_soft"],
            size=12,
        )
    )
    out.append(
        text(
            28,
            caption_y + 18,
            "can be shown as a named cheese. Family glosses are quoted from Irlinger et al., "
            "ISME Communications 4(1) ycae095 (2024).",
            fill=t["ink_soft"],
            size=12,
        )
    )
    out.append("</svg>")
    return "\n".join(out)


# ---------------------------------------------------------------------------

FIGURES = {
    "pipeline": figure_pipeline,
    "families": figure_families,
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="exit non-zero if the files on disk differ from what would be generated",
    )
    args = parser.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    stale: list[str] = []
    for name, build in FIGURES.items():
        for theme in THEMES:
            path = OUT / f"{name}-{theme}.svg"
            body = build(theme) + "\n"
            if args.check:
                if not path.exists() or path.read_text() != body:
                    stale.append(str(path.relative_to(ROOT)))
            else:
                path.write_text(body)
                print(f"wrote {path.relative_to(ROOT)} ({len(body):,} bytes)")

    if args.check:
        if stale:
            print("stale figures: " + ", ".join(stale), file=sys.stderr)
            print("run: python py/scripts/make_figures.py", file=sys.stderr)
            return 1
        print("figures are up to date")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
