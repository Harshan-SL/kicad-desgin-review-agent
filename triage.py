"""
Reads KiCad ERC/DRC JSON reports, groups the violations, looks each group up in a
small knowledge base (exact match on the KiCad violation type, TF-IDF similarity
for unknown types), ranks them, and writes a plain-language review.

SiliconSage additions (everything below is additive, the original functions keep
their behaviour): parsing from memory/bytes, net + layer extraction, categories,
overview statistics, cross-finding "hotspots" and a reusable TF-IDF ranker.
"""
import json
import math
import os
import re
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
SEVERITY_SCORE = {"error": 100, "warning": 40, "exclusion": 5, "ignore": 1, "info": 1}
BUCKETS = ("violations", "unconnected_items", "schematic_parity")
REF_RE = re.compile(r"(?<![A-Za-z0-9_])(#?[A-Z]{1,3}\d+)\b")       # R1, U3, C12, J2, TP4, #PWR01 ...
NET_RE = re.compile(r"\[([^\[\]]+)\]")                              # DRC items: "Track [SDA] on F.Cu"
LABEL_RE = re.compile(r"(?:Global |Hierarchical )?Label\s+'([^']+)'")  # ERC items: "Label 'ADC_IN'"
LAYER_RE = re.compile(r"\b((?:F|B)\.(?:Cu|Mask|Paste|Silkscreen|SilkS|CrtYd|Fab|Adhes)|In\d+\.Cu|Edge\.Cuts)\b")

MAX_REPORT_BYTES = 50 * 1024 * 1024
MAX_OCCURRENCES = 500          # stored per group (keeps the JSON export bounded)
CRITICAL_WEIGHT = 25           # error + exact KB match + KB weight >= this  ->  "critical"

# SiliconSage's own grouping of KiCad violation types, used only for charts and filters.
CATEGORY = {
    "Connectivity": ["pin_not_connected", "pin_not_driven", "pin_to_pin", "label_dangling",
                     "global_label_dangling", "wire_dangling", "endpoint_off_grid",
                     "no_connect_connected", "multiple_net_names", "unconnected_items",
                     "shorting_items", "net_conflict", "track_dangling", "via_dangling",
                     "isolated_copper"],
    "Power": ["power_pin_not_driven"],
    "Annotation & Libraries": ["duplicate_reference", "unannotated", "lib_symbol_issues",
                               "lib_symbol_mismatch", "footprint_link_issues",
                               "simulation_model_issue", "footprint_type_mismatch"],
    "Spacing & Clearance": ["clearance", "copper_edge_clearance", "hole_clearance",
                            "solder_mask_bridge"],
    "Placement": ["courtyards_overlap", "missing_courtyard"],
    "Fabrication Limits": ["track_width", "annular_width", "via_diameter", "drill_out_of_range"],
    "Silkscreen & Text": ["silk_over_copper", "silk_overlap", "silk_edge_clearance", "text_height"],
}
_TYPE_TO_CATEGORY = {t: c for c, ts in CATEGORY.items() for t in ts}


def _safe_ident(x, limit=64):
    """Violation types/severities are identifiers in real KiCad reports; strip anything else."""
    return re.sub(r"[^A-Za-z0-9_.\-]", "_", str(x))[:limit]


def _safe_text(x, limit=120):
    return re.sub(r"[`\r\n\t]", " ", str(x))[:limit]


def category_of(vtype):
    return _TYPE_TO_CATEGORY.get(vtype, "Other")


# ---------------- parsing ----------------
def find_violations(node, sheet="/", bucket="violations"):
    """Walk the JSON and yield every violation dict, whatever the report layout is."""
    if isinstance(node, dict):
        if isinstance(node.get("path"), str) and "violations" in node:
            sheet = node["path"]
        if {"type", "severity", "description"} <= node.keys() and "items" in node:
            yield sheet, bucket, node
            return
        for k, v in node.items():
            yield from find_violations(v, sheet, k if k in BUCKETS else bucket)
    elif isinstance(node, list):
        for v in node:
            yield from find_violations(v, sheet, bucket)


def looks_like_report(data):
    """True when the JSON has the shape of a KiCad ERC/DRC report (clean reports included)."""
    if isinstance(data, dict):
        if any(k in data for k in ("violations", "sheets", "unconnected_items", "schematic_parity")):
            return True
        return "kicad" in str(data.get("$schema", "")).lower()
    if isinstance(data, list):
        return any(True for _ in find_violations(data))
    return False


def detect_tool(data):
    """Best guess whether a parsed report is 'erc' or 'drc' (None if unsure)."""
    if not isinstance(data, dict):
        return None
    m = re.search(r"/(erc|drc)[.\w]*$", str(data.get("$schema", "")).lower())
    if m:
        return m.group(1)
    if "sheets" in data:
        return "erc"
    if any(k in data for k in ("violations", "unconnected_items", "schematic_parity")):
        return "drc"
    return None


def _item_texts(v):
    raw = v.get("items", [])
    return [i for i in raw if isinstance(i, dict)] if isinstance(raw, list) else []


def parse_report(data, tool, name="report"):
    """Parsed JSON -> (violations, meta). Raises ValueError when it is not a KiCad report."""
    if not isinstance(data, (dict, list)):
        raise ValueError("The file is valid JSON but not a KiCad report (expected a JSON object).")
    if not looks_like_report(data):
        raise ValueError("This JSON does not look like a KiCad ERC/DRC report "
                         "(no 'violations' or 'sheets' section found).")
    out = []
    for sheet, bucket, v in find_violations(data):
        raw = _item_texts(v)
        items = [str(i.get("description", "")) for i in raw]
        pos = [i.get("pos") for i in raw if i.get("pos")]
        nets = {m for t in items for m in LABEL_RE.findall(t)}
        if tool == "drc":
            nets |= {m.strip() for t in items for m in NET_RE.findall(t)
                     if m.strip() and not m.strip().startswith("<")}
        out.append({"tool": tool, "type": _safe_ident(v["type"]), "severity": _safe_ident(v["severity"]).lower(),
                    "description": str(v["description"]), "sheet": sheet, "bucket": bucket,
                    "items": items, "pos": pos,
                    "refs": sorted({m for t in items for m in REF_RE.findall(t)}),
                    "nets": sorted(nets),
                    "layers": sorted({m for t in items for m in LAYER_RE.findall(t)})})
    meta = {"source": _safe_text(data.get("source", name)) if isinstance(data, dict) else _safe_text(name),
            "kicad_version": _safe_text(data.get("kicad_version", "?"), 40) if isinstance(data, dict) else "?",
            "tool": tool}
    return out, meta


def load_report(path, tool):
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        try:
            data = json.load(f)
        except json.JSONDecodeError as e:
            raise ValueError("Invalid JSON in %s: %s" % (os.path.basename(path), e))
    return parse_report(data, tool, os.path.basename(path))


def load_report_bytes(raw, tool, name="uploaded.json"):
    """Same as load_report for an in-memory upload. Returns (violations, meta, detected_tool)."""
    if len(raw) > MAX_REPORT_BYTES:
        raise ValueError("%s is larger than %d MB." % (name, MAX_REPORT_BYTES // (1024 * 1024)))
    try:
        data = json.loads(raw.decode("utf-8-sig", errors="replace"))
    except json.JSONDecodeError as e:
        raise ValueError("Invalid JSON in %s: %s" % (name, e))
    v, meta = parse_report(data, tool, name)
    return v, meta, detect_tool(data)


# ---------------- knowledge base lookup ----------------
def load_kb(path=None):
    with open(path or os.path.join(HERE, "kb_kicad.json"), "r", encoding="utf-8") as f:
        return json.load(f)


def tokenize(text):
    return re.findall(r"[a-z0-9]+", text.lower())


def _idf(docs):
    n, df = len(docs), Counter()
    for d in docs:
        df.update(set(d))
    return {t: math.log((1 + n) / (1 + c)) + 1 for t, c in df.items()}


def _vec(tokens, idf):
    tf = Counter(tokens)
    return {t: tf[t] * idf[t] for t in tf if t in idf}


def _cos(a, b):
    dot = sum(a[t] * b.get(t, 0) for t in a)
    na, nb = math.sqrt(sum(x * x for x in a.values())), math.sqrt(sum(x * x for x in b.values()))
    return dot / (na * nb) if na and nb else 0.0


def rank_documents(query, texts):
    """TF-IDF + cosine ranking of `texts` against `query` -> [(score, index)] best first."""
    docs = [tokenize(t) for t in texts]
    if not docs:
        return []
    idf = _idf(docs)
    q = _vec(tokenize(query), idf)
    scored = [(_cos(q, _vec(d, idf)), i) for i, d in enumerate(docs)]
    return sorted(scored, key=lambda x: x[0], reverse=True)


def lookup(kb, vtype, description):
    """Exact type match first. Otherwise TF-IDF similarity between the violation text and the KB."""
    for e in kb:
        if e["type"] == vtype:
            return e, 1.0, "exact"
    docs = [tokenize(e["title"] + " " + e["explain"]) for e in kb]
    idf = _idf(docs)
    q = _vec(tokenize(description + " " + vtype.replace("_", " ")), idf)
    best = max(((_cos(q, _vec(d, idf)), e) for d, e in zip(docs, kb)), key=lambda x: x[0])
    if best[0] >= 0.25:
        return best[1], round(best[0], 2), "similar"
    return None, 0.0, "none"


# ---------------- grouping and ranking ----------------
def triage(violations, kb):
    groups = defaultdict(list)
    for v in violations:
        groups[(v["tool"], v["type"], v["severity"])].append(v)
    result = []
    for (tool, vtype, sev), vs in groups.items():
        entry, score, how = lookup(kb, vtype, vs[0]["description"])
        weight = entry["weight"] if entry else 5
        priority = SEVERITY_SCORE.get(sev, 10) + weight + min(len(vs), 20)
        refs = sorted({r for v in vs for r in v["refs"]})
        nets = sorted({n for v in vs for n in v.get("nets", [])})
        sheets = sorted({v["sheet"] for v in vs})
        result.append({
            "id": "%s:%s:%s" % (tool, vtype, sev),
            "tool": tool, "type": vtype, "severity": sev, "count": len(vs), "priority": priority,
            "category": category_of(vtype),
            "critical": bool(sev == "error" and how == "exact" and weight >= CRITICAL_WEIGHT),
            "kb_weight": weight if entry else None,
            "title": entry["title"] if entry else vtype.replace("_", " ").capitalize(),
            "explain": entry["explain"] if entry else "No knowledge-base entry for this violation type.",
            "fix": entry["fix"] if entry else "Open the item in KiCad and read the violation message.",
            "match": how, "match_score": score,
            "kb_type": entry["type"] if entry else None,
            "refs": refs[:12], "all_refs": refs[:100], "nets": nets[:50],
            "layers": sorted({l for v in vs for l in v.get("layers", [])}),
            "sheets": sheets,
            "messages": list(dict.fromkeys(v["description"] for v in vs))[:5],
            "examples": [i for v in vs[:3] for i in v["items"][:2]][:4],
            "locations": [p for v in vs[:3] for p in v["pos"][:1]],
            "occurrences": [{"description": v["description"], "items": v["items"],
                             "pos": v["pos"][:1], "sheet": v["sheet"]} for v in vs[:MAX_OCCURRENCES]],
        })
    result.sort(key=lambda g: g["priority"], reverse=True)
    return result


def summary_counts(violations):
    c = Counter((v["tool"], v["severity"]) for v in violations)
    return {"%s_%s" % k: n for k, n in sorted(c.items())}


# ---------------- SiliconSage: statistics for the dashboard ----------------
def overview_stats(groups):
    """Numbers for the dashboard, derived only from the grouped report data."""
    def bucket(sev):
        return sev if sev in ("error", "warning") else "other"
    s = {"total": 0, "error": 0, "warning": 0, "other": 0, "critical": 0, "critical_groups": 0,
         "groups": len(groups), "kb_exact": 0, "kb_similar": 0, "kb_none": 0,
         "by_tool": defaultdict(lambda: Counter()), "by_category": defaultdict(lambda: Counter())}
    for g in groups:
        b = bucket(g["severity"])
        s["total"] += g["count"]
        s[b] += g["count"]
        s["by_tool"][g["tool"]][b] += g["count"]
        s["by_category"][g["category"]][b] += g["count"]
        if g["critical"]:
            s["critical"] += g["count"]
            s["critical_groups"] += 1
        s["kb_" + {"exact": "exact", "similar": "similar"}.get(g["match"], "none")] += 1
    s["by_tool"] = {k: dict(v) for k, v in s["by_tool"].items()}
    s["by_category"] = {k: dict(v) for k, v in s["by_category"].items()}
    return s


def hotspots(groups, min_groups=2, limit=8):
    """Components / nets that show up in several different finding groups (facts from the report)."""
    seen = defaultdict(dict)                       # (kind, name) -> {group id: title}
    for g in groups:
        for r in g["all_refs"]:
            if not r.startswith("#"):
                seen[("component", r)][g["id"]] = g["title"]
        for n in g["nets"]:
            seen[("net", n)][g["id"]] = g["title"]
    out = [{"kind": k, "name": n, "group_ids": list(d), "titles": list(d.values()), "count": len(d)}
           for (k, n), d in seen.items() if len(d) >= min_groups]
    out.sort(key=lambda h: (-h["count"], h["kind"], h["name"]))
    return out[:limit]


def derive_name(metas, fallback="analysis"):
    for m in metas:
        src = re.split(r"[\\/]", str(m.get("source", "")))[-1]
        base = os.path.splitext(src)[0]
        if base:
            return base
    return fallback


def build_analysis(parsed, kb, name=None):
    """parsed: [{'tool','violations','meta'}] -> one analysis dict used by the app and exports."""
    allv = [v for p in parsed for v in p["violations"]]
    metas = [p["meta"] for p in parsed]
    groups = triage(allv, kb)
    return {"name": name or derive_name(metas), "metas": metas, "tools": [p["tool"] for p in parsed],
            "groups": groups, "counts": summary_counts(allv),
            "stats": overview_stats(groups), "hotspots": hotspots(groups)}


# ---------------- report ----------------
def to_markdown(name, groups, counts, metas, extra=""):
    L = ["# KiCad design review: %s" % name, ""]
    for m in metas:
        L.append("- Source: `%s` (KiCad %s)" % (m["source"], m["kicad_version"]))
    L += ["", "## Summary", "", "| Check | Errors | Warnings |", "|---|---|---|"]
    for tool in ("erc", "drc"):
        if any(k.startswith(tool) for k in counts):
            L.append("| %s | %d | %d |" % (tool.upper(), counts.get(tool + "_error", 0), counts.get(tool + "_warning", 0)))
    if not groups:
        return "\n".join(L + ["", "No violations were reported by the checks that were run. "
                              "ERC/DRC only check the rules that are configured; a clean report does "
                              "not prove the design works.", ""])
    L += ["", "## Fix these first", ""]
    for i, g in enumerate(groups[:5], 1):
        L.append("%d. **%s** (%s, %s) x%d. %s" % (i, g["title"], g["tool"].upper(), g["severity"], g["count"], g["fix"]))
    L += ["", "## Details", ""]
    for g in groups:
        L += ["### %s  [%s, %s, x%d]" % (g["title"], g["tool"].upper(), g["severity"], g["count"]),
              "- Meaning: " + g["explain"], "- Suggested fix: " + g["fix"]]
        if g["refs"]:
            L.append("- Components involved: " + ", ".join(g["refs"]))
        if g.get("nets"):
            L.append("- Nets / labels involved: " + ", ".join(g["nets"][:12]))
        for ex in g["examples"]:
            L.append("- Example item: " + ex)
        if g["match"] == "similar":
            L.append("- Note: matched by text similarity (%.2f), not an exact rule. Check manually." % g["match_score"])
        L.append("")
    if extra:
        L += [extra.rstrip(), ""]
    L += ["---", "Generated by a read-only review script. It never edits your design. A human decides what to fix.",
          "A clean ERC/DRC report does not prove the design is functionally correct.", ""]
    return "\n".join(L)
