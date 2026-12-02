#!/usr/bin/env python3
"""
KiCad Design Review Assistant.

Runs the KiCad command-line checks (ERC on the schematic, DRC on the PCB) as tools,
reads the JSON reports, groups and ranks the violations using a knowledge base,
and writes a plain-language review.  Read-only: it never modifies your design.

SiliconSage web app:  streamlit run app.py   (see README.md)

Usage:
  python review.py <project folder | file.kicad_sch | file.kicad_pcb>
  python review.py <project folder> --llm          (optional LLM summary, needs ANTHROPIC_API_KEY)
  python review.py --demo                          (no KiCad needed, uses demo/ reports)
Options: --kicad-cli PATH   --out DIR   --parity
"""
import argparse
import glob
import json
import os
import sys

import assistant
import kicad_tools
import triage

HERE = os.path.dirname(os.path.abspath(__file__))


def log(step, msg):
    print("[%s] %s" % (step, msg))


def find_project_files(target):
    """Return (schematic, pcb) for a folder or a single KiCad file."""
    if os.path.isfile(target):
        base = os.path.splitext(target)[0]
        sch = base + ".kicad_sch" if os.path.isfile(base + ".kicad_sch") else None
        pcb = base + ".kicad_pcb" if os.path.isfile(base + ".kicad_pcb") else None
        return sch, pcb
    pro = glob.glob(os.path.join(target, "*.kicad_pro"))
    if pro:
        base = os.path.splitext(pro[0])[0]
        sch = base + ".kicad_sch" if os.path.isfile(base + ".kicad_sch") else None
        pcb = base + ".kicad_pcb" if os.path.isfile(base + ".kicad_pcb") else None
        return sch, pcb
    schs = glob.glob(os.path.join(target, "*.kicad_sch"))
    pcbs = glob.glob(os.path.join(target, "*.kicad_pcb"))
    return (schs[0] if schs else None), (pcbs[0] if pcbs else None)


def llm_summary(groups, counts):
    """OPTIONAL: ask an LLM to write a short review from the grouped results (no design files are sent).
    Uses the same client as the SiliconSage app (assistant.call_llm)."""
    if not assistant.llm_status()["enabled"]:
        return "(LLM step skipped: set the ANTHROPIC_API_KEY environment variable to enable it.)"
    brief = [{k: g[k] for k in ("tool", "type", "severity", "count", "title", "refs")} for g in groups[:15]]
    prompt = ("You are reviewing a KiCad design check. Using ONLY the data below, write a short review "
              "for the engineer: what matters most, a sensible order to fix things, and which items "
              "look cosmetic. Do not invent violations.\n\nCounts: %s\nGroups: %s" % (json.dumps(counts), json.dumps(brief)))
    text, err = assistant.call_llm(prompt, max_tokens=700)
    return text if text else "(LLM step failed: %s)" % err


def main():
    ap = argparse.ArgumentParser(description="KiCad design review assistant")
    ap.add_argument("target", nargs="?", help="project folder or .kicad_sch / .kicad_pcb file")
    ap.add_argument("--demo", action="store_true", help="use bundled sample reports (no KiCad needed)")
    ap.add_argument("--kicad-cli", help="path to kicad-cli")
    ap.add_argument("--out", default=os.path.join(HERE, "reports"))
    ap.add_argument("--parity", action="store_true", help="also check PCB vs schematic parity")
    ap.add_argument("--llm", action="store_true", help="add an LLM-written summary (optional)")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)

    reports = []                       # (tool, json path)
    if a.demo:
        name = "demo"
        log("1/4", "demo mode: using the sample ERC/DRC reports in demo/")
        reports = [("erc", os.path.join(HERE, "demo", "erc_sample.json")),
                   ("drc", os.path.join(HERE, "demo", "drc_sample.json"))]
    else:
        if not a.target:
            ap.error("give a project folder or file, or use --demo")
        cli = kicad_tools.find_cli(a.kicad_cli)
        if not cli:
            log("!", "kicad-cli not found. Pass --kicad-cli PATH or set the KICAD_CLI environment variable.")
            return 1
        log("1/4", "using %s  (%s)" % (cli, kicad_tools.cli_version(cli)))
        sch, pcb = find_project_files(a.target)
        name = os.path.splitext(os.path.basename(sch or pcb or a.target))[0]
        log("2/4", "schematic: %s | pcb: %s" % (sch, pcb))
        if not sch and not pcb:
            log("!", "no .kicad_sch or .kicad_pcb found")
            return 1
        if sch:
            out = os.path.join(a.out, name + "_erc.json")
            ok, msg = kicad_tools.run_erc(cli, sch, out)
            log("tool", "run_erc -> " + msg)
            if ok:
                reports.append(("erc", out))
        if pcb:
            out = os.path.join(a.out, name + "_drc.json")
            ok, msg = kicad_tools.run_drc(cli, pcb, out, a.parity)
            log("tool", "run_drc -> " + msg)
            if ok:
                reports.append(("drc", out))
        if not reports:
            return 1

    log("3/4", "grouping and ranking violations")
    kb = triage.load_kb()
    allv, metas = [], []
    for tool, path in reports:
        try:
            v, meta = triage.load_report(path, tool)
        except (ValueError, OSError) as e:
            log("!", "could not read %s: %s" % (path, e))
            return 1
        allv += v
        metas.append(meta)
        log("info", "%s: %d violations read" % (tool.upper(), len(v)))
    groups = triage.triage(allv, kb)
    counts = triage.summary_counts(allv)

    md = triage.to_markdown(name, groups, counts, metas)
    if a.llm:
        log("llm", "asking the LLM for a summary")
        md += "\n## LLM summary (optional)\n\n" + llm_summary(groups, counts) + "\n"
    log("4/4", "writing report")
    md_path, js_path = os.path.join(a.out, name + "_review.md"), os.path.join(a.out, name + "_review.json")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(md)
    with open(js_path, "w", encoding="utf-8") as f:
        json.dump({"counts": counts, "groups": groups}, f, indent=2)
    print("\n" + md)
    print("Saved: %s\n       %s" % (md_path, js_path))
    return 0


if __name__ == "__main__":
    sys.exit(main())
