import html
import json
import sys
from pathlib import Path


STYLE = """
:root{color-scheme:light dark;font:16px/1.5 system-ui,sans-serif}
body{margin:0 auto;padding:2rem 1rem 5rem;max-width:70rem}
h1,h2{line-height:1.15} label{display:block;font-weight:600}
input{box-sizing:border-box;width:min(34rem,100%);padding:.6rem;margin:.5rem 0 1rem}
article{border:1px solid GrayText;border-radius:.75rem;padding:.8rem;margin:.5rem 0}
code{overflow-wrap:anywhere} .muted{color:GrayText} [hidden]{display:none}
"""
SCRIPT = """
const control = document.querySelector('#search');
const groupFilter = document.querySelector('#group');
const codeFilter = document.querySelector('#code');
const stageFilter = document.querySelector('#stage');
function filterReports() {
    const query = control.value.toLowerCase();
    let shown = 0;
    for (const card of document.querySelectorAll('article')) {
        const matchesGroup = !groupFilter.value || card.closest('section').dataset.group === groupFilter.value;
        const matchesCode = !codeFilter || !codeFilter.value || codeFilter.value === card.dataset.code;
        const matchesStage = !stageFilter || !stageFilter.value || stageFilter.value === card.dataset.stage;
        card.hidden = !matchesGroup || !matchesCode || !matchesStage || !card.textContent.toLowerCase().includes(query);
        if (!card.hidden) shown++;
    }
    for (const group of document.querySelectorAll('section')) {
        group.hidden = !group.querySelector('article:not([hidden])');
    }
    document.querySelector('#shown').textContent = shown + ' visible items';
    document.querySelector('#empty').hidden = shown !== 0;
}
control.addEventListener('input', filterReports);
groupFilter.addEventListener('change', filterReports);
if (codeFilter) codeFilter.addEventListener('change', filterReports);
if (stageFilter) stageFilter.addEventListener('change', filterReports);
"""


def escape(value):
    return html.escape(str(value), quote=True)


def finding_card(item, stage=""):
    return (f'<article data-code="{escape(item.get("code", ""))}" data-stage="{escape(stage)}"><strong>{escape(item.get("code", "Finding"))}</strong> '
            f'<code>{escape(item.get("source", ""))}:{escape(item.get("line", ""))}</code>'
            f'<div><code>{escape(item.get("reference", ""))}</code></div>'
            f'<p class="muted">{escape(item.get("hint", ""))}</p></article>')


def render(report):
    if not isinstance(report, dict):
        raise ValueError("Expected a Fixture Doctor report.")
    groups = []
    codes, stages = set(), set()
    if "new" in report and "existing" in report:
        groups.extend([(label, [finding_card(item) for item in report.get(label.lower(), [])])
                       for label in ("New", "Existing", "Resolved")])
        for side in ("base", "head"):
            records = report.get("out_of_scope", {}).get(side, [])
            groups.append((f"Outside scope ({side})", [finding_card(item) for item in records]))
        details = report.get("errors", [])
        groups.append(("Analysis errors", [f"<article>{escape(item)}</article>" for item in details]))
    elif isinstance(report.get("findings"), list):
        types = {}
        for item in report["findings"]:
            types.setdefault(item.get("certainty", item.get("severity", "Findings")), []).append(finding_card(item))
        groups.extend(sorted(types.items()))
    elif isinstance(report.get("projects"), list):
        for project in report["projects"]:
            cards = []
            for item in project["findings"]:
                code = item.get("code", "")
                stage = item.get("stage", "Static check")
                codes.add(code)
                stages.add(stage)
                cards.append(finding_card(item, stage))
            groups.append((project["project"], cards))
    elif isinstance(report.get("jobs"), list):
        statuses = {}
        for job in report["jobs"]:
            status = job["status"]
            card = (f"<article><strong>{escape(job['id'])}</strong> "
                    f"{escape(job['platform'])} / Godot {escape(job['godot'])}"
                    f"<div><code>{escape(job['report'])}</code></div></article>")
            statuses.setdefault(status, []).append(card)
        groups.extend(sorted(statuses.items()))
    else:
        raise ValueError("Expected a check, check-all, review-pr or matrix-report result.")
    impact_cards = []
    for item in report.get("impact", []):
        target = item["resource"]
        for chain in item["scenes"]:
            path = " → ".join([f"{edge['source']}:{edge['line']}" for edge in chain] + [target])
            impact_cards.append(f"<article><code>{escape(path)}</code></article>")
    if impact_cards:
        groups.append(("Affected scenes", impact_cards))
    visible_groups = [(label, cards) for label, cards in groups if cards]
    groups_html = "".join(
        f'<section data-group="{index}"><h2>{escape(label)}</h2>{"".join(cards)}</section>'
        for index, (label, cards) in enumerate(visible_groups, 1)
    )
    group_options = "".join(f'<option value="{index}">{escape(label)}</option>'
                            for index, (label, _) in enumerate(visible_groups, 1))
    filters = ""
    for key, label, values in (("code", "Finding code", codes), ("stage", "Stage", stages)):
        if values:
            options = "".join(f'<option value="{escape(value)}">{escape(value)}</option>' for value in sorted(values))
            filters += f'<label for="{key}">{label}</label><select id="{key}"><option value="">All</option>{options}</select>'
    total = sum(len(cards) for _, cards in groups)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'">
<title>Fixture Doctor report</title><style>{STYLE}</style></head>
<body><main><h1>Fixture Doctor report</h1>
<p class="muted">{escape(report.get("status", ""))}</p>
<label for="search">Search report items</label><input id="search" type="search">
<label for="group">Report section</label><select id="group"><option value="">All sections</option>{group_options}</select>
{filters}
<p id="shown" aria-live="polite">{total} visible items</p>
<p id="empty" {'hidden' if total else ''}>No report items match.</p>{groups_html}</main><script>{SCRIPT}</script></body></html>
"""


def add_command(commands):
    parser = commands.add_parser("html-report", help="Render a check, PR or CI matrix report as an offline HTML file")
    parser.add_argument("input", type=Path)
    parser.add_argument("--output", type=Path, required=True)


def run_cli(args):
    try:
        page = render(json.loads(args.input.read_text(encoding="utf-8-sig")))
        with args.output.open("x", encoding="utf-8", newline="\n") as file:
            file.write(page)
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        print(f"HTML_ERROR  {error}", file=sys.stderr)
        return 2
    return 0
