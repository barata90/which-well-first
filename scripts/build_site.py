"""Put the pages of the site and the README together. Every number comes from reports/public/kpis.json.

A token looks like {{limits.b_median|int}}. An unknown token stops the build, so no page can show a number that the
pipeline did not produce.

    python scripts/build_site.py        site_src/*.html -> site/*.html, site_src/_README.md -> README.md
"""

from __future__ import annotations

import html
import json
import re
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC, OUT = ROOT / "site_src", ROOT / "site"
SITE_URL = "https://which-well-first.vercel.app"
NAV = {
    "limits.html": "Limits",
    "pressure.html": "Pressure",
    "cases.html": "Cases",
    "database.html": "Database",
    "proof.html": "Proof",
    "first-90-days.html": "First 90 days",
}
BACK = (
    '<nav class="back" aria-label="Site"><a href="../proof.html#simulator">Which well first?</a> '
    "This is the simulated field, where every answer is known.</nav>"
)


def day(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.day} {d:%B} {d.year}"


WORDS = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen".split()
FORMATS = {
    "word": lambda x: WORDS[x],
    "Word": lambda x: WORDS[x].capitalize(),
    "int": lambda x: f"{round(x):,}",
    "pct": lambda x: f"{x * 100:.0f}%",
    "pct1": lambda x: f"{x * 100:.1f}%",
    "dec1": lambda x: f"{x:.1f}",
    "day": day,
    "json": json.dumps,
    "str": str,
}


def look_up(values: dict, path: str):
    here = values
    for part in path.split("."):
        here = here[int(part)] if isinstance(here, list) else here[part]
    return here


def fill(text: str, values: dict, where: str) -> str:
    def one(m: re.Match) -> str:
        path, _, fmt = m.group(1).partition("|")
        try:
            return FORMATS[fmt or "str"](look_up(values, path.strip()))
        except (KeyError, IndexError, TypeError) as e:
            raise SystemExit(f"{where}: no value for {{{{{m.group(1)}}}}} ({e!r})") from e

    return re.sub(r"\{\{([^}]+)\}\}", one, text)


def excerpt(text: str) -> str:
    """[[code|file|first line starts with|stop before a line that starts with]] becomes the real lines of that file."""

    def one(m: re.Match) -> str:
        path, first, stop = (x.strip() for x in m.group(1).split("|"))
        lines = (ROOT / path).read_text(encoding="utf-8").splitlines()
        a = next(i for i, x in enumerate(lines) if x.startswith(first))
        b = next((i for i, x in enumerate(lines) if i > a and x.startswith(stop)), len(lines))
        return '<pre tabindex="0"><code>' + html.escape("\n".join(lines[a:b]).rstrip()) + "</code></pre>"

    return re.sub(r"\[\[code\|([^\]]+)\]\]", one, text)


def table_rows(rows: list[list[str]], classes: tuple[str, ...]) -> str:
    def cell(value: str, css: str) -> str:
        return f'<td class="{css}">{value}</td>' if css else f"<td>{value}</td>"

    return "".join("<tr>" + "".join(map(cell, row, classes)) + "</tr>" for row in rows)


def extras(k: dict) -> dict:
    """Numbers that pages need in another shape."""
    reg, lim, engines, verdicts = k["register"], k["limits"], k["engines"], k["shutin"]["verdicts"]
    files, rules = {f["code"]: f for f in k["files"]}, k["data_quality"]["rules"]
    esc = html.escape
    questions = [[esc(r["question"]), f"{r['found']:,}", esc(r["treatment"]), esc(r["owner"])] for r in sorted(rules, key=lambda r: -r["found"])]
    sources = [
        [f'<a href="{esc(f["page_url"])}">{esc(f["title"])}</a>', esc(f["publisher"]), day(f["retrieved_on"]), esc(f["terms"])]
        for f in k["files"]
    ]
    x = {
        "retrieved": day(max(f["retrieved_on"] for f in k["files"])),
        "access_mb": (OUT / "files" / "well-records-access.zip").stat().st_size / 1e6,
        "sim_tables": (ROOT / "sql" / "sqlite" / "schema.sql").read_text().count("CREATE TABLE"),
        "counts": engines["sqlserver"]["tables"] | {"dq_rule": len(rules), "dq_finding": k["data_quality"]["findings"]},
        "dq_rows": table_rows(questions, ("", "right", "", "")),
        "source_rows": table_rows(sources, ("", "", "nowrap", "")),
        "browser_rows": lim["annuli"] + reg["open_serious"] + k["shutin"]["tests"] + lim["steel_spellings"],
        "sql_rows": engines["sqlserver"]["rows_loaded"],
        "wells_incomplete": lim["wells_with_gap"] - lim["wells_complete"],
        "next_share": lim["b_governed"]["next casing burst"],
        "register_records": files["aer_vent"]["rows_loaded"] + files["aer_casing"]["rows_loaded"],
        "close_first": reg["time_to_close"][0],
        "close_last": reg["time_to_close"][-1],
        "close_quickest": min(reg["time_to_close"], key=lambda r: r["median_days"]),
        "repair": {r["repair"].lower().replace(" ", "_"): r for r in reg["repair_durability"]},
        "shallow": reg["patch_or_cement"]["by_depth"][1],
        "top10_first": reg["failure_depth"]["by_period"][0],
        "top10_last": reg["failure_depth"]["by_period"][-1],
        "with_depth": reg["open_serious"] - reg["open_serious_without_depth"],
        "years": f"{reg['open_serious_median_years']:.1f}",
        "sim": engines["shutin_validation"],
        **{name.lower(): verdicts.get(name, 0) for name in ("HEAT", "UNCLEAR", "REBUILT")},
    }
    return k | {"dq": {r["rule_id"]: r["found"] for r in rules}, "file": files, "x": x}


def build_page(src: Path, layout: str, values: dict) -> str:
    text = src.read_text(encoding="utf-8")
    meta = dict(re.findall(r"^<!-- (\w+): (.*?) -->$", text, flags=re.M))
    body = re.sub(r"^<!-- \w+: .*? -->\n", "", text, flags=re.M)
    code = "\n".join(re.findall(r'<script type="module">\n(.*?)</script>', body, flags=re.S))
    body = re.sub(r"<script.*?</script>\n?", "", body, flags=re.S).strip()
    base = "/" if src.name == "404.html" else ""  # the 404 page is served at any depth
    script = ""
    if code:  # page scripts live in files, so the site can forbid inline script
        target = OUT / "assets" / "js" / "pages" / f"{src.stem}.js"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(fill(code, values, src.name).replace("'./assets/js/", "'../"), encoding="utf-8")
        script = f'<script type="module" src="{base}assets/js/pages/{src.stem}.js"></script>'
    here = {name: " aria-current=page" for name in NAV if name == src.name}
    page = {
        "base": base,
        "home": base or "./",
        "site": SITE_URL,
        "url": SITE_URL + ("/" if src.name == "index.html" else f"/{src.name}"),
        "title": meta["title"],
        "description": fill(meta["description"], values, src.name),
        "nav": "".join(f'<li><a href="{base}{name}"{here.get(name, "")}>{label}</a></li>' for name, label in NAV.items()),
        "body": excerpt(fill(body, values, src.name)),
        "script": script,
    }
    return fill(layout, values | {"page": page}, "_layout.html")


def build_simulator() -> None:
    """The dashboard of the simulated field, with the fonts of the site and a way back."""
    page = (ROOT / "docs" / "dashboard" / "index.html").read_text(encoding="utf-8")
    page = page.replace('<html lang="en">', '<html lang="en" data-theme="light">', 1)
    page = page.replace("</head>\n", (SRC / "_simulator_head.html").read_text(encoding="utf-8"), 1)
    page = re.sub(r"(<body[^>]*>)", rf"\1{BACK}", page, count=1)
    page = page.replace('class="tablewrap"', 'class="tablewrap" tabindex="0"')  # scroll by keyboard
    (OUT / "simulator").mkdir(exist_ok=True)
    (OUT / "simulator" / "index.html").write_text(page, encoding="utf-8")


def main() -> None:
    values = extras(json.loads((ROOT / "reports" / "public" / "kpis.json").read_text(encoding="utf-8")))
    layout = (SRC / "_layout.html").read_text(encoding="utf-8")
    pages = sorted(SRC.glob("[!_]*.html"))
    for src in pages:
        (OUT / src.name).write_text(build_page(src, layout, values), encoding="utf-8")
    build_simulator()
    readme = fill((SRC / "_README.md").read_text(encoding="utf-8"), values, "_README.md")
    (ROOT / "README.md").write_text(readme, encoding="utf-8")
    print(f"{len(pages)} pages, the simulator and README.md")


if __name__ == "__main__":
    main()
