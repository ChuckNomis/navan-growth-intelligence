"""Build the deck: presentation/deck/ + stored results -> presentation/dist/ (Claude Slides project, one HTML page) and a PDF.

Run: python presentation/build.py   (needs Google Chrome or Edge for the PDF)
It generates the two data tables from evaluations/results/final_v1.8.json and fills the {{...}} links in the slides.
"""
import json
import re
import subprocess
import sys
import tempfile
from html import escape
from pathlib import Path

HERE = Path(__file__).resolve().parent
DIST, PDF = HERE / "dist", HERE / "navan-growth-deck.pdf"
URL = "https://claude.ai/artifact/JjjwuDpbPDfVdMjdEM5v14"
BROWSERS = ["C:/Program Files/Google/Chrome/Application/chrome.exe",
            "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"]
MAIN = ["cover", "problem", "results", "attio", "quantum", "flow", "agent", "assess", "process", "improvements", "evaluation", "reassess",
        "signup", "production", "reliability", "golden", "feedback", "next", "close"]
APPENDIX = ["appendix", "attio-trace", "research-trace", "evidence", "execution", "tavily", "prompt-research", "contract", "prompt-full", "rules", "signals", "all-leads-1", "all-leads-2", "all-leads-3",
            "workload", "method", "devlog", "models", "healf", "cases", "signup-rules", "signup-all", "accuracy", "eval-design", "component-evals",
            "state-machine", "controls", "aws-why", "pilot", "roadmap-more", "sources"]
ORDER = MAIN + APPENDIX
# Each {{L:path|text}} in a slide is a link to the public repository. Its history has other commit IDs than the local one (docs/commit-map.md there).
REPO_URL, REPO_REF = "https://github.com/ChuckNomis/navan-growth-intelligence", "main"
PUBLIC_ONLY = {"docs/commit-map.md"}  # In the public repository, not in the local one.
ACTION = {"research_review": "Research", "ae_review": "AE review", "sales_qualification": "Qualification",
          "onboarding_assist": "Onboarding", "self_service": "Self-service"}
ARROW = ('<svg width="40" height="24" viewBox="0 0 40 24" aria-label="leads to" fill="none" stroke="#37455A" stroke-width="3" '
         'stroke-linecap="round" stroke-linejoin="round"><path d="M3 12H36M27 3l9 9-9 9"/></svg>')
# The browser part of the Slides page: what Slides does by itself, the preview and the PDF need as CSS.
BASE = """@page{size:1920px 1080px;margin:0}*{box-sizing:border-box;-webkit-print-color-adjust:exact}h1,h2,h3,p,ul,ol{margin:0}
body{margin:0}section{position:relative;width:1920px;height:1080px;overflow:hidden;break-after:page}aside{display:none}
table{border-collapse:collapse}td,th{padding:.35em .6em;border-bottom:1px solid #C3CCD6;vertical-align:top}"""


def dots():
    """One dot for each prospect: 16 without an estimate in Tier 3, 4 without an estimate in Tier 2, 23 with an estimate."""
    out = []
    for i in range(43):
        style = ('fill="#B9431A"' if i < 16 else 'fill="#24558F"' if i < 20 else 'fill="none" stroke="#6F7C8F" stroke-width="3"')
        out.append(f'<circle cx="{i % 15 * 46 + 20}" cy="{i // 15 * 46 + 20}" r="{17 if i < 20 else 15.5}" {style}/>')
    label = "43 dots, one for each prospect: 16 have no estimate and are in Tier 3, 4 have no estimate and are in Tier 2, 23 have an estimate"
    return f'<svg width="690" height="132" viewBox="0 0 690 132" aria-label="{label}">{"".join(out)}</svg>'


def circles(colors, columns, pitch):
    """Dots from left to right; a color that starts with "o" is an outline."""
    out = []
    for i, color in enumerate(colors):
        x, y = i % columns * pitch + pitch // 2, i // columns * pitch + pitch // 2
        style = f'fill="none" stroke="{color[1:]}" stroke-width="3"' if color[0] == "o" else f'fill="{color}"'
        out.append(f'<circle cx="{x}" cy="{y}" r="{pitch * .38:.1f}" {style}/>')
    width, height = columns * pitch, -(-len(colors) // columns) * pitch
    label = "43 dots, one for each prospect: 5 tier reviews (3 of them proposed upgrades), 7 sales calls in Tier 3 and 31 others"
    return f'<svg width="{width}" height="{height}" viewBox="0 0 {width} {height}" aria-label="{label}">{"".join(out)}</svg>'


def icon(name, x, y, size):
    """One official AWS architecture icon (deck/icons/) as a group inside a slide drawing, without ids, titles and clip paths."""
    text = (HERE / f"deck/icons/{name}.svg").read_text(encoding="utf-8")
    box = float(re.search(r'viewBox="0 0 (\d+)', text)[1])
    body = re.sub(r"<(title|defs)>.*?</\1>|\s(id|clip-path)=\"[^\"]*\"", "", re.search(r"<svg[^>]*>(.*)</svg>", text, re.S)[1], flags=re.S)
    return f'<g transform="translate({x} {y}) scale({int(size) / box:.4f})" stroke="none">{re.sub(r">\s+<", "><", body.strip())}</g>'


def repo_link(path, text):
    """A link to a file or a folder (path ends with "/") of the repository. The path must exist, so a moved file stops the build."""
    assert path in PUBLIC_ONLY or (HERE.parent / path.partition("#")[0]).exists(), path
    return f'<a href="{REPO_URL}/{"tree" if path.endswith("/") else "blob"}/{REPO_REF}/{path}">{text}</a>'


def slide(sid, title, table, foot, tint=False):
    return (f'<section id="{sid}"{" class=" + chr(34) + "tint" + chr(34) if tint else ""}>\n<h2>{title}</h2>\n{table}'
            f'<p class="foot">{foot}</p><div class="pageno"></div>\n</section>\n')


def table(widths, rows):
    def row(cells, tag):
        return "<tr>" + "".join(f'<{tag}{f" style={chr(34)}width:{w}%{chr(34)}" if tag == "th" else ""}>{c}</{tag}>'
                                for c, w in zip(cells, widths, strict=True)) + "</tr>\n"
    return '<table class="data">\n' + row(rows[0], "th") + "".join(row(r, "td") for r in rows[1:]) + "</table>\n"


def all_leads(leads):
    short = {"Ashley Engineering (Accrington) LLP": "Ashley Engineering LLP", "Precision Engineers (Pontefract) Ltd": "Precision Engineers Ltd",
             "J.E.M. Precision Engineering Ltd": "J.E.M. Precision Eng.", "Castlebroom Engineering Limited": "Castlebroom Engineering",
             "Thomas Brown Engineering Ltd": "Thomas Brown Eng.", "Moorside Manufacturing Ltd": "Moorside Manufacturing"}

    def count(n):
        return "unknown" if n is None else f"{n:,}"

    def tier(r):
        if r["tier_action"] == "upgrade":
            return f"<b>{r['baseline_tier']}, propose {r['recommended_tier']}</b>"
        return str(r["recommended_tier"]) + (", review" if r["tier_action"] == "review" else "")
    head = ["ID", "Company", "Annual GBV", "Staff given", "Staff used", "Tier", "Next action", "Rule", "Data gap"]
    rows = [[r["scenario_id"], escape(short.get(r["company"], r["company"])), f"${int(float(r['entered_gbv_usd'])):,}",
             count(r["estimated_employees"]), count(r["employees_used"]), tier(r), ACTION[r["follow_up"]],
             r["rules"][0].split("_")[0], "yes" if r["provisional"] else "no"] for r in leads]
    foot = ("Annual GBV and “staff given” are supplied, fictional data. “Staff used” is the count that the rules used. "
            "It can come from the research. Data gap: the decision is provisional. Web findings are hypotheses.")
    return {f"all-leads-{n}": slide(f"all-leads-{n}", f"Appendix: all 43 decisions, part {n} of 3",
                                    table([6, 20, 11, 11, 10, 13, 12, 6, 11], [head, *rows[a:b]]), foot, n == 2)
            for n, (a, b) in enumerate([(0, 15), (15, 29), (29, 43)], 1)}


def signup_all(leads):
    rows = [["Company", "Tier", "Next action at signup", "Travelers", "Bookings", "Change", "Result", "New next action"]]
    for r in (r for r in leads if r.get("post_signup")):
        p, rev = r["post_signup"], r["post_signup"]["revision"]
        new = rev["new_decision"]
        after = ACTION[new["follow_up_action"]] if new else ACTION[r["follow_up"]]
        changed = after != ACTION[r["follow_up"]]
        pct = int(p["growth_pct"])
        rows.append([r["company"], str(r["recommended_tier"]), ACTION[r["follow_up"]], str(p["travelers"]), str(p["bookings"]),
                     f"{'+' if pct > 0 else '−' if pct < 0 else ''}{abs(pct)}%", rev["action"].capitalize(),
                     f"<b>{after}</b>" if changed else "No change"])
    foot = ("Fictional activity data, first 30 days. The replay assumes that a person approved the proposed tier, so Attio shows Tier 2. "
            "It converts no booking count into dollars.")
    return {"signup-all": slide("signup-all", "Appendix: ten prospects, 30 days after signup",
                                table([19, 6, 20, 11, 10, 9, 11, 14], rows), foot, True)}


def check_figures(final, analysis):
    """The figures that the slides state as text. A change in the stored results stops the build."""
    leads, labels, jev = final["decisions"], analysis["labels_total"], analysis["routing_if_jev_decides"]["same"]
    calls = [r for r in leads if r["follow_up"] == "sales_qualification"]
    moved = [r for r in leads if r["tier_action"] != "keep"]
    assert len(leads) == 43 and final["policy_version"] == "1.8"
    assert [r["company"] for r in leads if r["tier_action"] == "upgrade"] == ["Attio", "Healf", "Retail Merchant Services"]
    assert (len(moved), len(calls), sum(r["baseline_tier"] == 3 for r in calls)) == (5, 13, 7)
    assert (sum(r["provisional"] for r in leads), sum(r["estimated_employees"] is None for r in leads)) == (30, 20)
    assert (final["totals"]["evidence_verified"], final["totals"]["evidence_items"]) == (3177, 3267)
    assert (labels["agree"], labels["one_uncertain"], sum(labels.values()), jev["tier"], jev["follow_up"]) == (122, 161, 301, 42, 28)
    assert analysis["unknown"]["openai"]["travel_intensity"] == 38
    revisions = [(r["follow_up"], r["recommended_tier"], r["post_signup"]["revision"]["new_decision"]) for r in leads if r.get("post_signup")]
    assert len(revisions) == 10 and sum(bool(n) and n["follow_up_action"] != f for f, _, n in revisions) == 6
    assert all(n is None or n["recommended_tier"] == t for _, t, n in revisions)
    policy = (HERE.parent / "policies/routing_policy.yaml").read_text(encoding="utf-8")  # The limits on "reassess" and "signup-rules".
    for limit in ("min_bookings: 10", "min_travelers: 3", "decline_pct: -20", "growth_pct: 40", "cooldown_days_between_tier_changes: 30",
                  "gbv_pct_below: 10 ", "employees_pct_below: 10 "):
        assert f"  {limit}" in policy, limit
    check_attio_run()


def check_attio_run():
    """The figures of the stored Attio run and the prompt quotes on "agent", "evidence", "execution" and "prompt-research"."""
    run = HERE.parent / "artifacts/20261212T113430Z/P-002"
    trace, extraction, bundle, manifest = (json.loads((run / f"{name}.json").read_text(encoding="utf-8"))
                                           for name in ("research_trace", "extraction", "evidence", "manifest"))
    items, pages = bundle["evidence"], [t for t in trace["trace"] if t["tool"] == "extract"]
    assert (trace["searches"], len(pages), next(t["chars"] for t in pages if t["source_id"] == "S9")) == (6, 14, 4669)
    assert "No reliable exact headcount" in trace["summary"]
    assert (len(items), sum(e["validation_status"] == "verified" for e in items), sum(e["scope"] == "unknown" for e in items)) == (104, 104, 4)
    assert sum("dropped" in w for w in extraction["warnings"]) == 15
    tokens = {k: (u["input_tokens"], u["output_tokens"]) for k, u in manifest["usage"].items()}
    assert tokens == {"research": (26688, 635), "extraction": (31916, 6873), "classify_openai": (22463, 505), "classify_jev": (24654, 326)}
    slide_text = (HERE / "deck/slides/prompt-research.html").read_text(encoding="utf-8")
    prompts = "".join((HERE.parent / f"prompts/{name}.md").read_text(encoding="utf-8") for name in ("research", "evidence_extraction"))
    for quote in re.findall(r"“(.+?)”", slide_text):
        for part in filter(None, (p.strip(" ;") for p in quote.split("…"))):
            assert part in prompts, part


def main():
    final, analysis = (json.loads((HERE.parent / f"evaluations/results/{name}_v1.8.json").read_text(encoding="utf-8"))
                       for name in ("final", "analysis"))
    check_figures(final, analysis)
    leads = final["decisions"]
    slides = {p.stem: p.read_text(encoding="utf-8") for p in (HERE / "deck/slides").glob("*.html")} | all_leads(leads) | signup_all(leads)
    assert set(slides) == set(ORDER), set(slides) ^ set(ORDER)
    css = (HERE / "deck/deck.css").read_text(encoding="utf-8")

    def fill(text, link):
        text = re.sub(r"\{\{I:(\w+) (\d+) (\d+) (\d+)\}\}", lambda m: icon(*m.groups()), text)
        text = re.sub(r"\{\{L:([^|}]+)\|([^}]+)\}\}", lambda m: repo_link(m[1], m[2]), text)
        text = text.replace("{{A}}", ARROW).replace("{{AL}}", ARROW.replace("#37455A", "#F7F6F2")).replace("{{DOTS}}", dots())
        text = text.replace("{{COMMIT}}", f"{REPO_URL}/commit/").replace("{{REPOTEXT}}", REPO_URL.removeprefix("https://")).replace("{{REPO}}", REPO_URL)
        text = text.replace("{{RESULTDOTS}}", circles(["#B9431A"] * 3 + ["#D98A66"] * 2 + ["#24558F"] * 7 + ["o#A9B4C2"] * 31, 8, 76))
        text = text.replace("{{COVERDOTS}}", circles(["#F0906A"] * 5 + ["#8FB4DE"] * 7 + ["o#5A6779"] * 31, 8, 64))
        text = re.sub(r"\{\{S:([\w-]+)\}\}", lambda m: link(m[1]), text)
        text = re.sub(r"\{\{N:([\w-]+)\}\}", lambda m: str(ORDER.index(m[1]) + 1), text)
        assert "{{" not in text, text[:200]
        return text
    index = json.loads((HERE / "deck/deck.json").read_text(encoding="utf-8")) | {"order": ORDER}
    (DIST / "project/slides").mkdir(parents=True, exist_ok=True)
    for old in (DIST / "project/slides").glob("*.html"):
        old.unlink()
    (DIST / "project/deck.json").write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8", newline="\n")
    (DIST / "project/deck.css").write_text(css, encoding="utf-8", newline="\n")
    for sid in ORDER:
        text = fill(slides[sid], lambda target: f"{URL}#slide-{ORDER.index(target) + 1}")
        (DIST / f"project/slides/{sid}.html").write_text(text, encoding="utf-8", newline="\n")
    fonts = "".join(f'<link rel="stylesheet" href="{f["href"]}">' for f in index["faces"].values())
    body = "\n".join(fill(slides[sid], lambda target: f"#{target}") for sid in ORDER)
    page = DIST / "deck.html"
    page.write_text(f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>{index["title"]}</title>{fonts}'
                    f"<style>{BASE}{css}</style></head><body>{body}</body></html>", encoding="utf-8", newline="\n")
    browser = next((b for b in BROWSERS if Path(b).exists()), None)
    if not browser:
        sys.exit("Chrome or Edge is not found. The HTML is ready, the PDF is not.")
    PDF.unlink(missing_ok=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:
        subprocess.run([browser, "--headless=new", "--disable-gpu", f"--user-data-dir={profile}", "--no-pdf-header-footer",
                        "--virtual-time-budget=15000", f"--print-to-pdf={PDF}", page.as_uri()], check=True, capture_output=True, timeout=180)
    assert PDF.exists(), "The browser wrote no PDF."
    print(f"{len(ORDER)} slides ({len(MAIN)} main). {PDF} {PDF.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
