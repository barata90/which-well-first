"""Open every page in Chrome, with the security headers of the live site, and use it the way a visitor would.

pip install playwright && python scripts/check_site.py            (uses an installed Google Chrome)
python scripts/check_site.py --url https://which-well-first.vercel.app
"""

from __future__ import annotations

import argparse
import functools
import http.server
import json
import re
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

SITE = Path(__file__).resolve().parents[1] / "site"
PAGES = [
    "index.html",
    "limits.html",
    "pressure.html",
    "cases.html",
    "database.html",
    "proof.html",
    "first-90-days.html",
]


class Handler(http.server.SimpleHTTPRequestHandler):
    rules = json.loads((SITE / "vercel.json").read_text())["headers"]

    def end_headers(self) -> None:
        for rule in self.rules:
            if re.fullmatch(rule["source"], self.path.split("?")[0]):
                for h in rule["headers"]:
                    self.send_header(h["key"], h["value"])
        super().end_headers()

    def log_message(self, *args) -> None:  # quiet
        pass


def serve() -> str:
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Handler, directory=str(SITE)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_port}"


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--url")
    p.add_argument("--chrome-arg", action="append", default=[])
    a = p.parse_args()
    base = (a.url or serve()).rstrip("/")
    done: list[str] = []

    def ok(name: str, value) -> None:
        assert value, name
        done.append(name)

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", args=["--no-sandbox", *a.chrome_arg])
        for width in (1280, 390):
            page = browser.new_page(viewport={"width": width, "height": 860})
            problems: list[str] = []
            page.on("pageerror", lambda e, problems=problems: problems.append(str(e)))
            page.on("console", lambda m, problems=problems: problems.append(m.text) if m.type == "error" else None)
            for name in PAGES:
                page.goto(f"{base}/{name}", wait_until="networkidle")
                page.wait_for_timeout(1300)
                ok(
                    f"{name} at {width}: no sideways scroll",
                    page.evaluate("document.documentElement.scrollWidth <= innerWidth"),
                )
                ok(f"{name} at {width}: no errors {problems}", not problems)
            page.close()

        page = browser.new_page(viewport={"width": 1280, "height": 900})
        text = lambda sel: page.locator(sel).first.inner_text()  # noqa: E731
        slide = lambda sel, v: page.locator(sel).first.evaluate(
            "(e, v) => { e.value = v; e.dispatchEvent(new Event('input')); }", v
        )  # noqa: E731
        page.goto(f"{base}/", wait_until="networkidle")
        page.wait_for_timeout(1400)
        slide("#bore input[type=range]", 980)
        ok("the pipe behind bursts too", "goes too" in text("#bore output"))
        page.get_by_role("button", name="Show another real well").click()
        page.wait_for_timeout(1300)
        ok("another well loads", "Vermilion 264" not in text("#bore"))
        slide("#alarm input", 2000)
        ok("alarm counts change", "2,000" in page.locator("#alarm svg").inner_html())
        page.fill("#grade-try", "hc q - 125")
        ok("a messy steel is read", "Q-125 steel" in text("#spellings"))
        page.fill("#grade-try", "banana")
        ok("nonsense goes to a person", "Not readable" in text("#spellings"))
        page.locator("#shutins circle[role=button]").nth(5).press("Enter")
        ok("a dot opens its curves by keyboard", "27 September 2009" not in text("#shutins p"))
        first = text("#list tbody tr td:nth-child(2)")
        slide("#w-age", 0)
        slide("#w-fluid", 40)
        ok("the list follows the points", text("#list tbody tr td:nth-child(2)") != first)

        page.goto(f"{base}/limits.html", wait_until="networkidle")
        page.fill("#find", "high island")
        ok("wells are found by area", "High Island" in text("#explorer h3"))
        page.fill("#find", "17-706-40826")
        ok("a well is found by API number", "Vermilion 264" in text("#explorer h3"))
        ok("calculator matches the hand calculation", "2,763" in text("#own table >> nth=1"))
        page.get_by_role("button", name="Add a pipe").click()
        ok("a pipe is added", page.locator("#own table >> nth=0 >> tbody tr").count() == 4)

        page.goto(f"{base}/pressure.html", wait_until="networkidle")
        page.get_by_role("button", name="Use the sample file").click()
        page.wait_for_selector("#own table")
        ok("the sample file is judged", "Test it" in text("#own table"))
        page.set_input_files("#csv", files=[{"name": "bad.csv", "mimeType": "text/csv", "buffer": b"a,b\n1,2\n"}])
        page.wait_for_timeout(300)
        ok("a wrong file gets a clear answer", "were not found" in text("#own"))

        page.goto(f"{base}/cases.html", wait_until="networkidle")
        page.select_option("#f-kind", "abandoned")
        ok("the filter works", "182 cases" in text("#list"))

        page.goto(f"{base}/database.html", wait_until="networkidle")
        page.wait_for_selector("#sql table", timeout=60000)
        for i in range(page.locator("#sql .asks button").count()):
            page.locator("#sql .asks button").nth(i).click()
            page.wait_for_function(
                "/\\d+ rows? in/.test(document.querySelector('#sql [role=status]').textContent)", timeout=30000
            )
            ok(f"question {i + 1} is answered", page.locator("#sql table tbody tr").count() > 0)
        page.fill("#query", "SELEC 1")
        page.get_by_role("button", name="Run", exact=True).click()
        page.wait_for_timeout(500)
        ok("a wrong query gets the database's answer", "syntax error" in text("#sql [role=status]"))
        browser.close()
    print(f"{len(done)} checks passed on {base}")


if __name__ == "__main__":
    main()
