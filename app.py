"""
SiliconSage - AI-assisted KiCad design review (Streamlit app).

    streamlit run app.py

Built on the existing engine: triage.py (parse / group / rank / TF-IDF knowledge-base lookup),
kicad_tools.py (kicad-cli ERC/DRC) and review.py (project file discovery). assistant.py adds the
AI debug workflow. The app is read-only: it never edits a schematic or PCB.
"""
import html
import os

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import assistant
import kicad_tools
import review
import triage

HERE = os.path.dirname(os.path.abspath(__file__))
DEMO_FILES = (("erc", os.path.join(HERE, "demo", "erc_sample.json")),
              ("drc", os.path.join(HERE, "demo", "drc_sample.json")))
PAGES = ("Overview", "Analyze Reports", "AI Debug Assistant")
SEV_COLORS = {"error": "#ef4444", "warning": "#f59e0b", "other": "#64748b"}
SEV_ICON = {"error": "\U0001F534", "warning": "\U0001F7E0", "other": "\u26AA"}
MAX_CHAT = 20

st.set_page_config(page_title="SiliconSage", page_icon="\U0001F9E0", layout="wide",
                   initial_sidebar_state="expanded")

CSS = """
<style>
:root{--ss-panel:#111a2e;--ss-panel2:#0e1627;--ss-border:#22304d;--ss-text:#e6edf7;--ss-muted:#8fa3c4;
--ss-accent:#38bdf8;--ss-err:#ef4444;--ss-warn:#f59e0b;--ss-kb:#2dd4bf;--ss-ai:#a78bfa;}
.block-container{padding-top:2.2rem;max-width:1320px}
#MainMenu,footer{visibility:hidden}
.ss-brand{display:flex;align-items:center;gap:10px;margin:2px 0 4px 0}
.ss-logo{width:34px;height:34px;border-radius:9px;background:linear-gradient(135deg,#38bdf8,#6366f1);
display:flex;align-items:center;justify-content:center;font-size:18px}
.ss-brand .n{font-size:1.25rem;font-weight:700;letter-spacing:.01em}
.ss-brand .t{font-size:.72rem;color:var(--ss-muted);margin-top:-2px}
.ss-title{font-size:1.9rem;font-weight:700;margin:0 0 2px 0}
.ss-sub{color:var(--ss-muted);margin:0 0 18px 0}
.ss-card{background:var(--ss-panel);border:1px solid var(--ss-border);border-radius:12px;padding:14px 16px;margin-bottom:10px}
.ss-metric .l{color:var(--ss-muted);font-size:.72rem;text-transform:uppercase;letter-spacing:.08em}
.ss-metric .v{font-size:2.1rem;font-weight:700;line-height:1.15}
.ss-metric .s{color:var(--ss-muted);font-size:.78rem}
.ss-chip{display:inline-block;padding:1px 9px;border-radius:999px;font-size:.7rem;font-weight:600;letter-spacing:.04em;
text-transform:uppercase;border:1px solid;margin-right:4px;white-space:nowrap}
.ss-error{background:rgba(239,68,68,.14);color:#fca5a5;border-color:rgba(239,68,68,.45)}
.ss-warning{background:rgba(245,158,11,.14);color:#fcd34d;border-color:rgba(245,158,11,.45)}
.ss-other{background:rgba(100,116,139,.18);color:#cbd5e1;border-color:rgba(100,116,139,.5)}
.ss-tool{background:rgba(56,189,248,.12);color:#7dd3fc;border-color:rgba(56,189,248,.45)}
.ss-kb{background:rgba(45,212,191,.12);color:#5eead4;border-color:rgba(45,212,191,.45)}
.ss-ai{background:rgba(167,139,250,.14);color:#c4b5fd;border-color:rgba(167,139,250,.5)}
.ss-crit{background:rgba(239,68,68,.9);color:#fff;border-color:#ef4444}
.ss-src{font-size:.78rem;color:var(--ss-muted);margin-left:6px}
.ss-kv{display:flex;gap:10px;font-size:.88rem;margin:3px 0}
.ss-kv .k{color:var(--ss-muted);min-width:118px;flex:0 0 118px}
.ss-kv .v{word-break:break-word}
.ss-mono{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:.78rem;background:#0a0f1c;
border:1px solid var(--ss-border);border-radius:6px;padding:5px 8px;margin:3px 0;white-space:pre-wrap;word-break:break-word}
.ss-row{display:flex;gap:10px;align-items:flex-start;padding:8px 0;border-bottom:1px solid var(--ss-border)}
.ss-row:last-child{border-bottom:none}
.ss-rank{background:#1a2744;border-radius:8px;min-width:26px;height:26px;display:flex;align-items:center;
justify-content:center;font-weight:700;font-size:.85rem;color:#7dd3fc}
.ss-row .tt{font-weight:600}.ss-row .fx{color:var(--ss-muted);font-size:.85rem}
.ss-note{color:var(--ss-muted);font-size:.8rem}
.ss-side{font-size:.8rem;color:var(--ss-muted)}
.ss-hero{text-align:center;padding:34px 10px}
.ss-hero h2{margin:0 0 6px 0}
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)


# ---------------- small helpers ----------------
def H(s):
    """Collapse HTML to one line (indentation would turn into a Markdown code block)."""
    return " ".join(line.strip() for line in s.strip().splitlines())


def esc(x):
    return html.escape(str(x), quote=True)


def sev_class(sev):
    return "ss-" + (sev if sev in ("error", "warning") else "other")


def sev_chip(sev):
    return '<span class="ss-chip %s">%s</span>' % (sev_class(sev), esc(sev))


def tool_chip(tool):
    return '<span class="ss-chip ss-tool">%s</span>' % esc(tool.upper())


def source_chip(kind):
    """The three kinds of content are always labelled."""
    text = {"tool": "Tool finding", "kb": "Knowledge base", "ai": "AI-generated \u00b7 advisory"}[kind]
    return '<span class="ss-chip ss-%s">%s</span>' % (kind, text)


def kv(k, v_html):
    return '<div class="ss-kv"><div class="k">%s</div><div class="v">%s</div></div>' % (esc(k), v_html)


def mono(text):
    return '<div class="ss-mono">%s</div>' % esc(text)


def group_title(g):
    """Plain-text title: for similarity matches show the real type, not the KB title as if it were the type."""
    return g["type"] if g["match"] == "similar" else g["title"]


def match_text(g):
    return {"exact": "exact", "similar": "similar (%.2f)" % g["match_score"]}.get(g["match"], "none")


@st.cache_data(show_spinner=False)
def get_kb():
    return triage.load_kb()


@st.cache_data(show_spinner=False, ttl=30)
def cli_info(override):
    cli = kicad_tools.find_cli(override or None)
    return (cli, kicad_tools.cli_version(cli)) if cli else (None, None)


def init_state():
    for k, v in {"analysis": None, "ai_items": [], "chat": [], "page": PAGES[0], "pending_q": None,
                 "source_kind": None}.items():
        st.session_state.setdefault(k, v)


def notify(level, text):
    """Messages raised while analysing; shown after the rerun (a message drawn before st.rerun() would be lost)."""
    st.session_state.setdefault("notices", []).append((level, text))


def show_notices():
    for level, text in st.session_state.pop("notices", []):
        {"warning": st.warning, "error": st.error}.get(level, st.info)(text)


def goto(page, question=None):
    st.session_state["page"] = page
    if question:
        st.session_state["pending_q"] = question


def set_analysis(analysis, kind):
    st.session_state.analysis = analysis
    st.session_state.source_kind = kind
    st.session_state.ai_items = []
    st.session_state.chat = []


def clear_analysis():
    set_analysis(None, None)


def llm_on():
    s = assistant.llm_status()
    return bool(s["enabled"] and st.session_state.get("use_llm", True))


# ---------------- analysis runners (each reuses the existing engine) ----------------
def run_pipeline(sources, kind, label):
    """sources: [(tool, loader)] where loader() -> (violations, meta). Shows real progress."""
    kb = get_kb()
    with st.status("Analyzing %s" % label, expanded=True) as status:
        bar = st.progress(0.0, text="Starting")
        parsed = []
        n = len(sources)
        try:
            for i, (tool, loader) in enumerate(sources):
                bar.progress(i / (n + 1), text="Reading %s report" % tool.upper())
                v, meta = loader()
                tool = meta.get("tool", tool)
                parsed.append({"tool": tool, "violations": v, "meta": meta})
                st.write("%s: %d violations read" % (tool.upper(), len(v)))
            bar.progress(n / (n + 1), text="Grouping, matching the knowledge base and ranking")
            analysis = triage.build_analysis(parsed, kb)
            bar.progress(1.0, text="Done")
        except (ValueError, OSError) as e:
            status.update(label="Analysis failed", state="error")
            st.error(str(e))
            return False
        set_analysis(analysis, kind)
        st.write("%d groups ranked" % len(analysis["groups"]))
        status.update(label="Analysis complete", state="complete", expanded=False)
    return True


def run_demo():
    missing = [p for _, p in DEMO_FILES if not os.path.isfile(p)]
    if missing:
        st.error("Demo files are missing: " + ", ".join(os.path.basename(p) for p in missing))
        return False
    return run_pipeline([(t, (lambda p=p, t=t: triage.load_report(p, t))) for t, p in DEMO_FILES], "demo", "the demo reports")


def run_uploads(erc_file, drc_file):
    sources = []
    for declared, f in (("erc", erc_file), ("drc", drc_file)):
        if f is None:
            continue

        def loader(f=f, declared=declared):
            raw = f.getvalue()
            v, meta, detected = triage.load_report_bytes(raw, declared, f.name)
            if detected and detected != declared:      # the file itself says which check it is: trust that
                notify("warning", "%s was uploaded as %s but is a %s report (from its schema/structure), so it was "
                                  "analysed as %s." % (f.name, declared.upper(), detected.upper(), detected.upper()))
                v, meta, _ = triage.load_report_bytes(raw, detected, f.name)
            return v, meta
        sources.append((declared, loader))
    return run_pipeline(sources, "upload", "the uploaded reports")


def run_kicad(target, cli, parity):
    """Runs kicad-cli (read-only on the design) and analyses the JSON it writes into reports/."""
    out_dir = os.path.join(HERE, "reports")
    os.makedirs(out_dir, exist_ok=True)
    target = os.path.abspath(os.path.expanduser(target.strip().strip('"')))
    if not os.path.exists(target):
        st.error("Path not found: %s" % target)
        return False
    sch, pcb = review.find_project_files(target)
    if not sch and not pcb:
        st.error("No .kicad_sch or .kicad_pcb file found there.")
        return False
    name = os.path.splitext(os.path.basename(sch or pcb))[0]
    outputs = []
    with st.status("Running KiCad checks", expanded=True) as status:
        st.write("kicad-cli: %s" % cli)
        bar = st.progress(0.0, text="Starting")
        steps = [("erc", sch), ("drc", pcb)]
        for i, (tool, path) in enumerate(steps):
            if not path:
                st.write("No %s file found, skipping %s." % ("schematic" if tool == "erc" else "PCB", tool.upper()))
                continue
            bar.progress(i / 3, text="Running %s on %s" % (tool.upper(), os.path.basename(path)))
            out = os.path.join(out_dir, "%s_%s.json" % (name, tool))
            ok, msg = (kicad_tools.run_erc(cli, path, out) if tool == "erc"
                       else kicad_tools.run_drc(cli, path, out, parity))
            st.write("%s: %s" % (tool.upper(), msg))
            if ok:
                outputs.append((tool, out))
            else:
                notify("warning", "%s run failed: %s" % (tool.upper(), msg))
        if not outputs:
            status.update(label="KiCad run failed", state="error")
            return False
        bar.progress(2 / 3, text="Parsing reports")
    ok = run_pipeline([(t, (lambda p=p, t=t: triage.load_report(p, t))) for t, p in outputs], "kicad", name)
    return ok


# ---------------- charts ----------------
def style(fig, height=330, title=None):
    fig.update_layout(template="plotly_dark", paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                      height=height, margin=dict(l=8, r=8, t=44 if title else 8, b=8),
                      title=dict(text=title, x=0, font=dict(size=14)) if title else None,
                      legend=dict(orientation="h", y=-0.12), font=dict(color="#cbd5e1"))
    fig.update_xaxes(gridcolor="#1e2a44", zerolinecolor="#1e2a44")
    fig.update_yaxes(gridcolor="#1e2a44")
    return fig


def fig_severity(stats):
    labels = [("Errors", "error"), ("Warnings", "warning"), ("Other", "other")]
    items = [(n, stats[k], SEV_COLORS[k]) for n, k in labels if stats[k]]
    fig = go.Figure(go.Pie(labels=[i[0] for i in items], values=[i[1] for i in items], hole=0.62, sort=False,
                           marker=dict(colors=[i[2] for i in items], line=dict(color="#0b1220", width=2)),
                           textinfo="label+value"))
    fig.add_annotation(text="<b>%d</b><br>violations" % stats["total"], showarrow=False, font=dict(size=15))
    return style(fig, title="Severity distribution")


def fig_category(stats):
    cats = sorted(stats["by_category"], key=lambda c: sum(stats["by_category"][c].values()))
    fig = go.Figure()
    for sev, name in (("error", "Errors"), ("warning", "Warnings"), ("other", "Other")):
        vals = [stats["by_category"][c].get(sev, 0) for c in cats]
        if any(vals):
            fig.add_bar(y=cats, x=vals, orientation="h", name=name, marker_color=SEV_COLORS[sev])
    fig.update_layout(barmode="stack")
    return style(fig, title="Violations by category")


def fig_types(groups):
    top = sorted(groups, key=lambda g: (-g["count"], -g["priority"]))[:10]
    labels, seen = [], set()
    for g in top:
        lab = "%s \u00b7 %s" % (group_title(g), g["tool"].upper())
        if lab in seen:
            lab += " (%s)" % g["severity"]
        seen.add(lab)
        labels.append(lab)
    fig = go.Figure(go.Bar(
        y=labels, x=[g["count"] for g in top], orientation="h",
        marker_color=[SEV_COLORS.get(g["severity"], SEV_COLORS["other"]) for g in top],
        customdata=[[g["priority"], g["severity"], match_text(g)] for g in top],
        hovertemplate="%{y}<br>occurrences: %{x}<br>priority: %{customdata[0]}<br>severity: %{customdata[1]}"
                      "<br>KB match: %{customdata[2]}<extra></extra>"))
    fig.update_yaxes(autorange="reversed")
    return style(fig, title="Most frequent violation types")


def fig_tools(stats):
    tools = [t for t in ("erc", "drc") if t in stats["by_tool"]]
    fig = go.Figure()
    for sev, name in (("error", "Errors"), ("warning", "Warnings"), ("other", "Other")):
        vals = [stats["by_tool"][t].get(sev, 0) for t in tools]
        if any(vals):
            fig.add_bar(x=[t.upper() for t in tools], y=vals, name=name, marker_color=SEV_COLORS[sev])
    fig.update_layout(barmode="stack")
    return style(fig, title="ERC vs DRC")


def plot(fig, key):
    st.plotly_chart(fig, width="stretch", key=key, config={"displaylogo": False})


# ---------------- reusable blocks ----------------
def page_header(title, sub):
    st.markdown('<div class="ss-title">%s</div><div class="ss-sub">%s</div>' % (esc(title), esc(sub)),
                unsafe_allow_html=True)


def metric_card(label, value, sub="", color="#e6edf7"):
    return H('<div class="ss-card ss-metric"><div class="l">%s</div><div class="v" style="color:%s">%s</div>'
             '<div class="s">%s</div></div>' % (esc(label), color, esc(value), esc(sub)))


def download_buttons(analysis, prefix):
    c1, c2 = st.columns(2)
    items = st.session_state.ai_items
    c1.download_button("\u2B07 Markdown report", assistant.engineering_markdown(analysis, items),
                       file_name="%s_siliconsage_report.md" % analysis["name"], mime="text/markdown",
                       key=prefix + "_md", width="stretch")
    c2.download_button("\u2B07 JSON diagnostics", assistant.diagnostics_json(analysis, items),
                       file_name="%s_siliconsage_diagnostics.json" % analysis["name"], mime="application/json",
                       key=prefix + "_json", width="stretch")


def tool_facts_html(g):
    """What kicad-cli reported for this group. Every report-derived string is escaped."""
    rows = [kv("Violation type", "<code>%s</code>" % esc(g["type"])),
            kv("Severity", sev_chip(g["severity"]) + (' <span class="ss-chip ss-crit">critical</span>' if g["critical"] else "")),
            kv("Check", tool_chip(g["tool"])), kv("Occurrences", esc(g["count"]))]
    if g["refs"]:
        rows.append(kv("Components", esc(", ".join(g["refs"]))))
    if g["nets"]:
        rows.append(kv("Nets / labels", esc(", ".join(g["nets"][:12]))))
    if g["layers"]:
        rows.append(kv("Layers", esc(", ".join(g["layers"]))))
    if g["sheets"] and g["tool"] == "erc":
        rows.append(kv("Sheet(s)", esc(", ".join(g["sheets"]))))
    if g["locations"]:
        pts = ", ".join("(%s, %s)" % (p.get("x"), p.get("y")) for p in g["locations"][:3] if isinstance(p, dict))
        if pts:
            rows.append(kv("Position (mm)", esc(pts)))
    rows.append("<div class='ss-note' style='margin-top:6px'>Original message(s)</div>")
    rows += [mono(m) for m in g["messages"][:3]]
    if g["examples"]:
        rows.append("<div class='ss-note' style='margin-top:6px'>Example items</div>")
        rows += [mono(e) for e in g["examples"][:3]]
    return "".join(r.strip() for r in rows)


def render_tool_box(g):
    st.markdown(source_chip("tool") + '<span class="ss-src">kicad-cli report</span>', unsafe_allow_html=True)
    st.markdown(tool_facts_html(g), unsafe_allow_html=True)


def render_kb_box(g, steps=True):
    st.markdown(source_chip("kb") + '<span class="ss-src">kb_kicad.json + templates</span>', unsafe_allow_html=True)
    if g["match"] == "none":
        st.markdown("No knowledge-base entry for this type. Read the original message and open the item in KiCad.")
    else:
        if g["match"] == "similar":
            st.warning("Unknown violation type. Closest entry: **%s** (similarity %.2f). Treat this guidance as a "
                       "hint and check manually." % (g["title"], g["match_score"]))
        st.markdown("**Meaning / likely cause:** " + g["explain"])
        st.markdown("**Suggested fix:** " + g["fix"])
    st.caption("KB match: %s \u00b7 %s" % (match_text(g), assistant.why_ranked(g)))
    if steps:
        st.markdown("**Debug steps**")
        for i, s in enumerate(assistant.debug_steps(g), 1):
            st.markdown("%d. %s" % (i, s))


def render_ai_records(kind):
    recs = [r for r in st.session_state.ai_items if r["kind"] == kind]
    for r in recs:
        with st.container(border=True):
            st.markdown(source_chip("ai") + '<span class="ss-src">%s \u00b7 %s</span>' % (esc(r["model"]), esc(r["created"])),
                        unsafe_allow_html=True)
            st.markdown("**%s**" % r["title"])
            st.markdown(r["text"])
    return bool(recs)


def put_ai_record(rec):
    """Keep only the latest record of the one-off kinds (root_cause, summary)."""
    if rec["kind"] in ("root_cause", "summary"):
        st.session_state.ai_items = [r for r in st.session_state.ai_items if r["kind"] != rec["kind"]]
    st.session_state.ai_items.append(rec)


def need_analysis():
    st.markdown('<div class="ss-card ss-hero"><h2>No analysis loaded yet</h2>'
                '<div class="ss-sub">Load the demo reports (no KiCad needed), upload ERC/DRC JSON reports, or run KiCad.</div></div>',
                unsafe_allow_html=True)
    c1, c2, _ = st.columns([1, 1, 2])
    if c1.button("\u25B6 Run demo analysis", key="need_demo", type="primary", width="stretch"):
        if run_demo():
            st.rerun()
    c2.button("Go to Analyze Reports", key="need_go", on_click=goto, args=("Analyze Reports",), width="stretch")


# ---------------- page 1: Overview ----------------
def page_overview():
    a = st.session_state.analysis
    page_header("Overview", "Severity, categories and priorities from the loaded ERC/DRC reports.")
    show_notices()
    if not a:
        need_analysis()
        return
    stt, groups = a["stats"], a["groups"]
    top = st.columns([3, 1, 1])
    top[0].markdown('<span style="font-weight:600">%s</span> <span class="ss-src">%s</span>'
                    % (esc(a["name"]), esc(" \u00b7 ".join("%s (KiCad %s)" % (m.get("tool", "?").upper(), m["kicad_version"]) for m in a["metas"]))),
                    unsafe_allow_html=True)
    with top[1]:
        st.download_button("\u2B07 Markdown", assistant.engineering_markdown(a, st.session_state.ai_items),
                           file_name="%s_siliconsage_report.md" % a["name"], mime="text/markdown",
                           key="ov_md", width="stretch")
    with top[2]:
        st.download_button("\u2B07 JSON", assistant.diagnostics_json(a, st.session_state.ai_items),
                           file_name="%s_siliconsage_diagnostics.json" % a["name"], mime="application/json",
                           key="ov_json", width="stretch")

    exact_pct = round(100 * stt["kb_exact"] / stt["groups"]) if stt["groups"] else 0
    cols = st.columns(5)
    cols[0].markdown(metric_card("Total violations", stt["total"], "%d groups" % stt["groups"]), unsafe_allow_html=True)
    cols[1].markdown(metric_card("Errors", stt["error"], "must be reviewed", "#f87171"), unsafe_allow_html=True)
    cols[2].markdown(metric_card("Warnings", stt["warning"], "may be cosmetic", "#fbbf24"), unsafe_allow_html=True)
    cols[3].markdown(metric_card("Critical", stt["critical"], "%d groups \u00b7 KB weight \u2265 %d" % (stt["critical_groups"], triage.CRITICAL_WEIGHT), "#ef4444"),
                     unsafe_allow_html=True)
    cols[4].markdown(metric_card("KB coverage", "%d%%" % exact_pct, "%d exact \u00b7 %d similar \u00b7 %d unknown" % (stt["kb_exact"], stt["kb_similar"], stt["kb_none"]), "#5eead4"),
                     unsafe_allow_html=True)

    if not groups:
        st.success("No violations were reported by the checks that were run.")
        st.info(assistant.DISCLAIMER)
        return

    c1, c2 = st.columns(2)
    with c1:
        plot(fig_severity(stt), "ch_sev")
    with c2:
        plot(fig_category(stt), "ch_cat")
    c3, c4 = st.columns([3, 2])
    with c3:
        plot(fig_types(groups), "ch_types")
    with c4:
        plot(fig_tools(stt), "ch_tools")

    left, right = st.columns([3, 2])
    with left:
        st.markdown("#### Fix these first")
        rows = []
        for i, g in enumerate(groups[:5], 1):
            rows.append('<div class="ss-row"><div class="ss-rank">%d</div><div><div class="tt">%s %s %s &times;%d</div>'
                        '<div class="fx">%s</div></div></div>'
                        % (i, esc(group_title(g)), tool_chip(g["tool"]), sev_chip(g["severity"]), g["count"], esc(g["fix"])))
        st.markdown('<div class="ss-card">%s</div>' % "".join(rows), unsafe_allow_html=True)
        st.caption("Ranked by severity + knowledge-base importance + occurrence count (see AI Debug Assistant for the breakdown).")
    with right:
        st.markdown("#### Analysis summary")
        lines = ["%s check: <b>%d</b> errors, <b>%d</b> warnings" % (t.upper(), stt["by_tool"][t].get("error", 0), stt["by_tool"][t].get("warning", 0))
                 for t in ("erc", "drc") if t in stt["by_tool"]]
        lines.append("<b>%d</b> occurrences flagged critical (errors with KB weight \u2265 %d)" % (stt["critical"], triage.CRITICAL_WEIGHT))
        for h in a["hotspots"][:3]:
            lines.append("%s <b>%s</b> appears in %d groups" % (esc(h["kind"]), esc(h["name"]), h["count"]))
        unknown = [g for g in groups if g["match"] != "exact"]
        if unknown:
            lines.append("<b>%d</b> group(s) without an exact KB entry need manual review" % len(unknown))
        st.markdown('<div class="ss-card">%s</div>' % "".join("<div class='ss-kv'>\u2022 <div>%s</div></div>" % l for l in lines),
                    unsafe_allow_html=True)
        st.caption(assistant.DISCLAIMER)


# ---------------- page 2: Analyze Reports (+ Failure Explorer) ----------------
def page_analyze():
    page_header("Analyze Reports", "Load KiCad ERC/DRC results, then explore every finding.")
    show_notices()
    t_up, t_demo, t_kicad = st.tabs(["Upload JSON reports", "Demo reports", "Run KiCad checks"])

    with t_up:
        st.caption("Export with `kicad-cli sch erc --format json ...` / `kicad-cli pcb drc --format json ...`, "
                   "or from KiCad's checker dialogs. Files are parsed in memory and never modified.")
        c1, c2 = st.columns(2)
        erc = c1.file_uploader("ERC report (.json)", type=["json"], key="up_erc")
        drc = c2.file_uploader("DRC report (.json)", type=["json"], key="up_drc")
        if st.button("Analyze uploaded reports", type="primary", disabled=not (erc or drc), key="go_upload"):
            if run_uploads(erc, drc):
                st.rerun()

    with t_demo:
        st.write("Runs the bundled sample ERC and DRC reports. No KiCad installation needed.")
        c1, c2, c3 = st.columns([1.2, 1, 1])
        if c1.button("\u25B6 Run demo analysis", type="primary", key="go_demo", width="stretch"):
            if run_demo():
                st.rerun()
        for col, (tool, path) in zip((c2, c3), DEMO_FILES):
            if os.path.isfile(path):
                with open(path, "rb") as f:
                    col.download_button("\u2B07 Sample %s JSON" % tool.upper(), f.read(), file_name=os.path.basename(path),
                                        mime="application/json", key="dl_demo_" + tool, width="stretch")

    with t_kicad:
        override = st.text_input("kicad-cli path (optional)", value="", key="cli_override",
                                 placeholder=r"C:\Program Files\KiCad\9.0\bin\kicad-cli.exe")
        cli, ver = cli_info(override.strip())
        if cli:
            st.success("kicad-cli found: %s  (%s)" % (cli, ver))
        else:
            st.info("kicad-cli was not found. Install KiCad 8 or newer, set the `KICAD_CLI` environment variable, or "
                    "enter its path above. Uploads and the demo work without it.")
        target = st.text_input("Project folder or .kicad_sch / .kicad_pcb file", key="kicad_target",
                               placeholder=r"C:\path\to\your\project")
        parity = st.checkbox("Also check PCB against schematic (parity)", key="kicad_parity")
        st.caption("Read-only: `kicad-cli` only reads the design and writes JSON reports into `reports/`.")
        if st.button("Run ERC + DRC", type="primary", key="go_kicad", disabled=not (cli and target.strip())):
            if run_kicad(target, cli, parity):
                st.rerun()

    a = st.session_state.analysis
    st.divider()
    if not a:
        st.info("Load reports above to see the Failure Explorer.")
        return
    explorer(a)


def _blob(g):
    items = " ".join(" ".join(o["items"]) for o in g["occurrences"][:50])
    return " ".join([g["title"], g["type"], g["type"].replace("_", " "), g["explain"], g["fix"], g["tool"], g["severity"],
                     g["category"], " ".join(g["all_refs"]), " ".join(g["nets"]), " ".join(g["layers"]),
                     " ".join(g["messages"]), items]).lower()


SORTS = {
    "Priority (high \u2192 low)": lambda g: (-g["priority"], g["type"]),
    "Occurrences (high \u2192 low)": lambda g: (-g["count"], -g["priority"]),
    "Severity (errors first)": lambda g: ({"error": 0, "warning": 1}.get(g["severity"], 2), -g["priority"]),
    "Violation type (A \u2192 Z)": lambda g: (g["type"], g["tool"]),
    "Check (ERC / DRC)": lambda g: (g["tool"], -g["priority"]),
}


def explorer(a):
    groups = a["groups"]
    st.markdown("### Failure Explorer")
    if not groups:
        st.success("No violations were reported by the checks that were run.")
        st.info(assistant.DISCLAIMER)
        return
    r1 = st.columns([3, 2, 2])
    query = r1[0].text_input("Search", key="fx_q", placeholder="type, message, component (U1), net (GND), layer \u2026")
    sort = r1[1].selectbox("Sort by", list(SORTS), key="fx_sort")
    crit = r1[2].toggle("Critical only", key="fx_crit")
    r2 = st.columns(3)
    tools = r2[0].multiselect("Check", sorted({g["tool"].upper() for g in groups}), key="fx_tool")
    sevs = r2[1].multiselect("Severity", sorted({g["severity"] for g in groups}), key="fx_sev")
    cats = r2[2].multiselect("Category", sorted({g["category"] for g in groups}), key="fx_cat")

    words = query.lower().split()
    res = [g for g in groups
           if (not tools or g["tool"].upper() in tools) and (not sevs or g["severity"] in sevs)
           and (not cats or g["category"] in cats) and (not crit or g["critical"])
           and all(w in _blob(g) for w in words)]
    res.sort(key=SORTS[sort])
    st.caption("%d of %d finding groups \u00b7 %d occurrences" % (len(res), len(groups), sum(g["count"] for g in res)))
    if not res:
        st.warning("No findings match these filters.")
        return

    pmax = max(g["priority"] for g in groups)
    df = pd.DataFrame([{
        "Severity": "%s %s" % (SEV_ICON.get(g["severity"], SEV_ICON["other"]), g["severity"]),
        "Check": g["tool"].upper(), "Violation": group_title(g), "Type": g["type"], "Count": g["count"],
        "Priority": g["priority"], "Category": g["category"], "Critical": "yes" if g["critical"] else "",
        "Components / nets": ", ".join((g["refs"] + g["nets"])[:8]), "KB match": match_text(g)} for g in res])
    st.dataframe(df, hide_index=True, width="stretch", height=min(420, 38 + 35 * len(df)),
                 column_config={"Priority": st.column_config.ProgressColumn("Priority", min_value=0, max_value=pmax, format="%d"),
                                "Count": st.column_config.NumberColumn("Count", format="%d")})

    limit = 25
    show_all = len(res) > limit and st.checkbox("Show all %d detail panels (default: first %d)" % (len(res), limit), key="fx_all")
    for g in res if show_all else res[:limit]:
        head = "%s %s \u2014 %s \u00b7 %s \u00b7 \u00d7%d" % (SEV_ICON.get(g["severity"], SEV_ICON["other"]), group_title(g),
                                                            g["tool"].upper(), g["severity"], g["count"])
        with st.expander(head):
            c1, c2 = st.columns(2)
            with c1:
                with st.container(border=True):
                    render_tool_box(g)
            with c2:
                with st.container(border=True):
                    render_kb_box(g, steps=False)
            occ = pd.DataFrame([{"Original message": o["description"], "Items": " | ".join(o["items"]),
                                 "Position (mm)": ", ".join("(%s, %s)" % (p.get("x"), p.get("y")) for p in o["pos"] if isinstance(p, dict)),
                                 "Sheet": o["sheet"]} for o in g["occurrences"]])
            st.caption("All occurrences (%d)" % len(occ))
            st.dataframe(occ, hide_index=True, width="stretch", height=min(260, 38 + 35 * len(occ)), key="occ_" + g["id"])
            st.button("Ask the AI Debug Assistant about this", key="ask_" + g["id"], on_click=goto,
                      args=("AI Debug Assistant", "What causes %s and how do I fix it?" % g["type"].replace("_", " ")))


# ---------------- page 3: AI Debug Assistant ----------------
def page_ai():
    a = st.session_state.analysis
    page_header("AI Debug Assistant", "Prioritised diagnosis, root-cause hints and answers grounded in your report.")
    s = assistant.llm_status()
    if llm_on():
        st.markdown(source_chip("ai") + ' LLM mode (%s). Explanations are AI-generated and advisory. Only grouped '
                    'finding summaries are sent, never schematic or PCB files.' % esc(s["model"]), unsafe_allow_html=True)
    else:
        why = "disabled in the sidebar" if s["enabled"] else "no `ANTHROPIC_API_KEY` configured"
        st.markdown(source_chip("kb") + " Knowledge-base mode (%s). Guidance comes from `kb_kicad.json` and the report data; "
                    "nothing is generated." % why, unsafe_allow_html=True)
    st.markdown('<span class="ss-note">Legend: </span>%s %s %s' % (source_chip("tool"), source_chip("kb"), source_chip("ai")),
                unsafe_allow_html=True)
    if not a:
        need_analysis()
        return
    if not a["groups"]:
        st.success("No violations were reported by the checks that were run.")
        st.info(assistant.DISCLAIMER)
        return

    t1, t2, t3 = st.tabs(["1 \u00B7 Priority diagnosis", "2 \u00B7 Ask about a violation", "3 \u00B7 Engineering summary"])
    with t1:
        diagnosis_tab(a)
    with t2:
        qa_tab(a)
    with t3:
        summary_tab(a)


def diagnosis_tab(a):
    groups = a["groups"]
    n = len(groups)
    top_n = st.slider("Findings to analyse", 3, min(10, n), min(5, n), key="diag_n") if n > 3 else n
    if a["hotspots"]:
        with st.container(border=True):
            st.markdown('<span class="ss-chip ss-tool">Derived from report data</span><span class="ss-src">shared components / nets</span>',
                        unsafe_allow_html=True)
            for h in a["hotspots"][:5]:
                st.markdown("- " + assistant.hotspot_sentence(h))
    for i, g in enumerate(assistant.priority_findings(a, top_n), 1):
        with st.container(border=True):
            st.markdown('<div class="ss-row"><div class="ss-rank">%d</div><div class="tt" style="font-size:1.05rem">%s %s %s &times;%d</div></div>'
                        % (i, esc(group_title(g)), tool_chip(g["tool"]), sev_chip(g["severity"]), g["count"]), unsafe_allow_html=True)
            c1, c2 = st.columns(2)
            with c1:
                render_tool_box(g)
            with c2:
                render_kb_box(g)

    st.markdown("#### AI root-cause analysis")
    if llm_on():
        if st.button("Generate AI explanation for these findings", key="go_rca", type="primary"):
            with st.spinner("Asking the model\u2026"):
                rec, err = assistant.ai_root_cause_analysis(a, top_n)
            if rec:
                put_ai_record(rec)
            else:
                st.error("The LLM step failed (%s). The knowledge-base guidance above is still valid." % err)
        render_ai_records("root_cause")
    else:
        st.info("Add `ANTHROPIC_API_KEY` to `.env` (see `.env.example`) to enable AI-written explanations. "
                "The tool findings and knowledge-base guidance above work without it.")


def ask(question, a):
    with st.spinner("Thinking\u2026"):
        res = assistant.answer_question(question, a, get_kb(), use_llm=llm_on(), history=st.session_state.chat[::-1])
    st.session_state.chat.insert(0, res)       # newest first
    del st.session_state.chat[MAX_CHAT:]
    rec = assistant.qa_record(res)
    if rec:
        put_ai_record(rec)


def qa_tab(a):
    groups = a["groups"]
    st.caption("Ask about a violation type, a component (e.g. `U1`), a net, or what to fix first. If the report and the "
               "knowledge base cannot answer, the assistant says so instead of guessing.")
    sugg = ["What should I fix first?", "What causes %s?" % group_title(groups[0]).replace("_", " ")]
    if a["hotspots"]:
        sugg.append("Tell me about %s" % a["hotspots"][0]["name"])
    cols = st.columns(len(sugg))
    for i, (c, q) in enumerate(zip(cols, sugg)):
        if c.button(q, key="sugg_%d" % i, width="stretch"):
            st.session_state.pending_q = q
    with st.form("ask_form", clear_on_submit=True):
        q = st.text_input("Your question", key="ask_text", placeholder="Why is U1 pin 7 flagged?")
        submitted = st.form_submit_button("Ask", type="primary")
    pending = st.session_state.pop("pending_q", None)
    if submitted and q.strip():
        ask(q, a)
    elif pending:
        ask(pending, a)

    if not st.session_state.chat:
        st.info("No questions yet.")
    for idx, res in enumerate(st.session_state.chat):
        with st.chat_message("user"):
            st.write(res["question"])
        with st.chat_message("assistant"):
            report = [m for m in res["matches"] if m["kind"] == "report"]
            if report:
                with st.container(border=True):
                    st.markdown(source_chip("tool") + '<span class="ss-src">what the report contains</span>', unsafe_allow_html=True)
                    for m in report:
                        g = m["group"]
                        sc = "" if m["score"] is None else ' <span class="ss-note">relevance %.2f</span>' % m["score"]
                        st.markdown("%s %s %s &times;%d%s" % (esc(group_title(g)), tool_chip(g["tool"]), sev_chip(g["severity"]), g["count"], sc),
                                    unsafe_allow_html=True)
                        if g["refs"] or g["nets"]:
                            st.caption("Components/nets: " + ", ".join((g["refs"] + g["nets"])[:10]))
            with st.container(border=True):
                if res["mode"] == "llm":
                    st.markdown(source_chip("ai") + '<span class="ss-src">written by the model from the data above</span>', unsafe_allow_html=True)
                else:
                    st.markdown(source_chip("kb") + '<span class="ss-src">knowledge base and report data</span>', unsafe_allow_html=True)
                st.markdown(res["text"])
            if res["error"]:
                st.caption("LLM unavailable for this answer (%s); showing knowledge-base guidance instead." % res["error"])
    if st.session_state.chat and st.button("Clear conversation", key="clear_chat"):
        st.session_state.chat = []
        st.session_state.ai_items = [r for r in st.session_state.ai_items if r["kind"] != "qa"]
        st.rerun()


def summary_tab(a):
    st.markdown(source_chip("tool") + source_chip("kb") + '<span class="ss-src">built from the report and knowledge base, no generation</span>',
                unsafe_allow_html=True)
    with st.container(border=True):
        st.markdown(assistant.summary_markdown(a))
    st.markdown("#### AI narrative")
    if llm_on():
        if st.button("Generate AI engineering summary", key="go_sum", type="primary"):
            with st.spinner("Asking the model\u2026"):
                rec, err = assistant.ai_engineering_summary(a)
            if rec:
                put_ai_record(rec)
            else:
                st.error("The LLM step failed (%s). The summary above is unaffected." % err)
        render_ai_records("summary")
    else:
        st.info("AI narrative is available when an API key is configured. The summary above is complete without it.")
    st.markdown("#### Export")
    download_buttons(a, "sum")
    st.caption("Exports keep tool findings, knowledge-base guidance and AI-generated text in separate, labelled sections.")
    with st.expander("Preview the Markdown report"):
        st.code(assistant.engineering_markdown(a, st.session_state.ai_items), language="markdown")


# ---------------- sidebar + routing ----------------
def sidebar():
    with st.sidebar:
        st.markdown('<div class="ss-brand"><div class="ss-logo">\U0001F9E0</div><div><div class="n">SiliconSage</div>'
                    '<div class="t">KiCad design review assistant</div></div></div>', unsafe_allow_html=True)
        st.divider()
        st.radio("Navigation", PAGES, key="page", label_visibility="collapsed")
        st.divider()
        a = st.session_state.analysis
        st.markdown("**Loaded analysis**")
        if a:
            stt = a["stats"]
            st.markdown(H('<div class="ss-card"><div style="font-weight:600">%s</div>'
                          '<div class="ss-side">%d errors \u00b7 %d warnings \u00b7 %d critical</div>'
                          '<div class="ss-side">source: %s</div></div>'
                          % (esc(a["name"]), stt["error"], stt["warning"], stt["critical"], esc(st.session_state.source_kind))),
                        unsafe_allow_html=True)
            st.button("Clear analysis", key="clear_all", on_click=clear_analysis, width="stretch")
        else:
            st.markdown('<div class="ss-side">Nothing loaded.</div>', unsafe_allow_html=True)
        st.markdown("**AI mode**")
        s = assistant.llm_status()
        st.toggle("Use LLM for explanations", value=True, key="use_llm", disabled=not s["enabled"])
        st.markdown('<div class="ss-side">%s</div>' % (
            "Model: %s" % esc(s["model"]) if s["enabled"] else "No API key set: knowledge-base mode."), unsafe_allow_html=True)
        cli, _ = cli_info("")
        st.markdown("**KiCad CLI**")
        st.markdown('<div class="ss-side">%s</div>' % ("\u2705 detected" if cli else "\u2B1C not found (optional)"), unsafe_allow_html=True)
        st.divider()
        st.markdown('<div class="ss-side">Read-only and advisory. A clean ERC/DRC report does not prove a design works. '
                    'An engineer decides what to change.</div>', unsafe_allow_html=True)


def main():
    init_state()
    try:
        get_kb()
    except (OSError, ValueError) as e:
        st.error("Could not load kb_kicad.json: %s" % e)
        st.stop()
    sidebar()
    {"Overview": page_overview, "Analyze Reports": page_analyze, "AI Debug Assistant": page_ai}[st.session_state.page]()


main()
