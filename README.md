# SiliconSage: AI-assisted KiCad design review

SiliconSage is a local web app for hardware engineers. Upload KiCad **ERC/DRC JSON reports** (or run the checks
through `kicad-cli`), see what is wrong and in what order to fix it, and get **advisory** debugging help.
It extends the original *KiCad Design Review Assistant*: the same engine (`triage.py`, `kicad_tools.py`,
`review.py`, `kb_kicad.json`) now sits behind a Streamlit dashboard. It is **read-only**: it never edits your
schematic or PCB, and every recommendation is a suggestion for an engineer to judge.

## Quick start (Windows)

Requires Python 3.10 or newer.

```
pip install -r requirements.txt
streamlit run app.py
```

or just double-click **`run.bat`** (creates `.venv`, installs requirements, starts the app at
http://localhost:8501). If Streamlit asks for an email address on first start, press Enter.

Then open **Analyze Reports > Demo reports > Run demo analysis**. No KiCad installation is needed for the demo
or for uploaded reports.

## The three pages

| Page | What it does |
|---|---|
| **Overview** | Total / error / warning / critical counts, KB coverage, interactive Plotly charts (severity, category, most frequent types, ERC vs DRC), "Fix these first" list, analysis summary, Markdown and JSON download. |
| **Analyze Reports** | Load data three ways: upload ERC/DRC JSON, run the demo, or run `kicad-cli` on a project. Below that, the **Failure Explorer**: search, filter (check, severity, category, critical only), sort, a sortable table, and an expandable panel per finding with the original message, components, nets, layers, positions, occurrence count, likely cause, recommended fix and the knowledge-base match with its similarity score. |
| **AI Debug Assistant** | One workflow in three tabs: (1) priority diagnosis with root-cause hints and debug steps, plus an optional LLM explanation; (2) ask questions about a violation, component or net; (3) engineering summary and export. |

### What is a tool finding, what is guidance, what is AI?

Every block in the app and every export is labelled with where it came from:

- **Tool finding** is what `kicad-cli` actually reported: counts, original messages, items, positions.
- **Knowledge base** is hand-written guidance from `kb_kicad.json` plus templated debug steps built from the report.
- **AI-generated** is text written by an optional LLM from the data above. Always advisory.

Rules the assistant follows: it answers only from the loaded report and the knowledge base, says so when it
cannot answer instead of guessing, marks similarity matches ("unknown type, closest KB entry ...") as less certain,
and never claims a design is correct because ERC/DRC are clean.

**Critical** means: severity `error`, an *exact* knowledge-base match, and a KB importance weight of at least 25.
Unknown or similarity-matched types are never labelled critical.

### Optional AI explanations

Without an API key the app runs in knowledge-base mode and everything works. To enable LLM explanations:

1. Copy `.env.example` to `.env`.
2. Set `ANTHROPIC_API_KEY=...` (optionally `KICAD_REVIEW_MODEL`). `.env` is git-ignored; keys are read from the
   environment and never hard-coded.
3. Restart the app. The sidebar shows the AI mode and has a switch to turn the LLM off.

Only grouped finding summaries (type, severity, counts, component/net names, original messages) are sent.
Schematic and PCB files never are. Report text is treated as untrusted data in the prompt. If the API call
fails, the app falls back to the knowledge-base answer and tells you why.

### Running KiCad from the app

Open **Analyze Reports > Run KiCad checks**. The app looks for `kicad-cli` via the path you enter, the `KICAD_CLI`
variable, `PATH`, then the default Windows install folders (KiCad 8, 9, 10). If it is not found the tab says so and
uploads/demo still work. Enter a project folder or a `.kicad_sch` / `.kicad_pcb` file. `kicad-cli` is started with
an argument list (no shell), a timeout, and only writes JSON into `reports/`.

## Project layout

```
app.py             Streamlit app (UI only; three pages, charts, explorer, exports)
assistant.py       AI debug workflow: retrieval, KB fallback, optional LLM, summaries, Markdown/JSON export
triage.py          (existing, extended) parse JSON, group, rank, TF-IDF knowledge-base lookup, statistics
kicad_tools.py     (existing, hardened) find_cli, run_erc, run_drc via kicad-cli
review.py          (existing) command-line workflow; its --llm step now shares assistant.call_llm
kb_kicad.json      (existing, unchanged) 37 KiCad violation types: meaning, fix, importance weight
demo/              sample ERC and DRC reports
reports/           generated output (demo_review.md is tracked, raw JSON is git-ignored)
tests/             unit tests for the engine and the assistant
.streamlit/        dark theme and upload-size settings
requirements.txt   streamlit, plotly
.env.example       optional settings (API key, model, kicad-cli path)
run.bat            one-click launcher for Windows
```

How the existing code is reused: `triage.load_report/find_violations` still parse the reports (now also from
uploaded bytes, with clear errors for malformed or non-KiCad JSON); `triage.lookup` (exact match, then TF-IDF +
cosine similarity) still matches the knowledge base and now also powers question answering via
`triage.rank_documents`; `triage.triage` still groups and ranks; `kicad_tools` still runs ERC/DRC; `review.py`
still works from the command line.

## Tests

```
python -m unittest discover -s tests -v
```

The tests need no KiCad, network or API key. They cover parsing (including malformed and clean reports),
grouping and ranking, knowledge-base lookup, critical flagging, the assistant's no-guessing behaviour, the LLM
fallback (mocked), export structure, and the `kicad_tools` failure paths.

## Command line (still works)

The original script is unchanged in behaviour and is useful for batch runs.

### Try it (no KiCad needed)

```
python review.py --demo
```
Look at `reports/demo_review.md`.

### Run it on your own KiCad project (Windows)

Open a normal terminal in this folder. If `kicad-cli` is not on your PATH, pass it:

```
python review.py "C:\path\to\your\project"
python review.py "C:\path\to\your\project" --kicad-cli "C:\Program Files\KiCad\10.0\bin\kicad-cli.exe"
```
The folder should contain the `.kicad_pro`, `.kicad_sch` and `.kicad_pcb` files. You can also pass a
single `.kicad_sch` or `.kicad_pcb` file. Raw reports and the review are saved in `reports/`.

Check the CLI flags once on your machine (they are what the tool uses):
```
kicad-cli sch erc -h
kicad-cli pcb drc -h
```
Used commands:
`kicad-cli sch erc --format json --severity-all -o out.json file.kicad_sch`
`kicad-cli pcb drc --format json --severity-all --all-track-errors -o out.json file.kicad_pcb`

Options: `--parity` (also check PCB against schematic), `--out DIR`, `--llm` (see below).

## How the engine works

1. **Tools:** `run_erc` and `run_drc` call `kicad-cli` and return a JSON report.
2. **Parse:** `find_violations` walks the JSON and collects every violation (type, severity, items).
3. **Group:** violations are grouped by (check, type, severity), so 40 "pin not connected" become one entry.
4. **Knowledge base:** each group is looked up by its KiCad violation type. Unknown types fall back to
   TF-IDF + cosine similarity against the knowledge base text and are marked "check manually".
5. **Rank:** priority = severity score + importance weight + count. Shorts and unrouted nets rank above
   cosmetic silkscreen warnings.
6. **Report:** "Fix these first", then details with the components involved and example items.
7. **Optional LLM step (`--llm` on the CLI, the AI Debug Assistant in the app):** sends only the grouped
   summary (no design files) to an LLM. Needs `ANTHROPIC_API_KEY`. Both use the same client, `assistant.call_llm`.

## Be honest about what it is

- It is an **AI-assisted design review tool**, not an autonomous agent. A fixed script chooses the
  tools; the LLM (if enabled) only writes explanations and answers from the grouped data.
- To make it an agent: give an LLM the tool functions, let it choose which to call, read the result and
  decide the next step in a loop, with a human approving any change. Say this as a next step.
- It was built against the **documented report layout and the sample reports** and has been run on a real
  KiCad 10 project (see `reports/ESP32_Wifi2CAN_Rev0.1_review.md`). If a report reads 0 violations or errors out,
  open the JSON and check that it has a `violations` (DRC) or `sheets` (ERC) section.
- The knowledge base is hand-written, so it only explains types it knows. Others get a generic message.
- ERC/DRC only check rules you configured. A clean report does not mean the design works.

## Interview talking points

"I built a small review assistant around kicad-cli. It runs ERC and DRC as tools, parses the JSON
reports, groups and ranks the violations with a knowledge base, and writes a short review. For unknown
violation types it falls back to TF-IDF similarity. It is read-only, and an engineer decides what to
fix. The same pattern, tools plus log parsing plus retrieval plus a human in the loop, applies to
simulation and emulation logs in verification flows. A next step is letting an LLM choose the tools."

Questions to prepare: What does ERC check vs DRC? Why group violations? How did you rank them? Why
is it read-only? What is the difference between this and an agent? How would you test it? What are
its limits?

## Resume entry (only after you ran it on a real project)

**KiCad Design Review Assistant** | Python, kicad-cli, JSON, TF-IDF
- Built a Python tool that runs KiCad ERC/DRC through `kicad-cli`, parses JSON reports, and groups and
  ranks violations using a knowledge base with similarity-based fallback.
- Generates a prioritized plain-language review with likely causes and fixes; optional LLM-written summary.
