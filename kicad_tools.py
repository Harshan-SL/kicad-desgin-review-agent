"""
The 'tools' the assistant can call. Each tool wraps one kicad-cli command and
returns (ok, message). Nothing here modifies your design files: ERC and DRC
only read the project and write a JSON report.
"""
import os
import shutil
import subprocess

COMMON_WINDOWS_PATHS = [
    r"C:\Program Files\KiCad\10.0\bin\kicad-cli.exe",
    r"C:\Program Files\KiCad\9.0\bin\kicad-cli.exe",
    r"C:\Program Files\KiCad\8.0\bin\kicad-cli.exe",
]


def find_cli(override=None):
    """Locate kicad-cli: --kicad-cli flag, KICAD_CLI env var, PATH, then common install folders."""
    candidates = [override, os.environ.get("KICAD_CLI"), shutil.which("kicad-cli")] + COMMON_WINDOWS_PATHS
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    return None


def cli_version(cli):
    """Version string of kicad-cli, or 'unknown' if it cannot be run."""
    try:
        r = subprocess.run([cli, "version"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return (r.stdout or r.stderr).strip() or "unknown"


def run_erc(cli, sch_file, out_json):
    """Electrical rules check on a schematic -> JSON report."""
    cmd = [cli, "sch", "erc", "--format", "json", "--severity-all", "-o", out_json, sch_file]
    return _run(cmd, out_json)


def run_drc(cli, pcb_file, out_json, parity=False):
    """Design rules check on a PCB -> JSON report."""
    cmd = [cli, "pcb", "drc", "--format", "json", "--severity-all", "--all-track-errors",
           "-o", out_json, pcb_file]
    if parity:
        cmd.insert(-1, "--schematic-parity")
    return _run(cmd, out_json)


def _run(cmd, out_json):
    if os.path.exists(out_json):
        os.remove(out_json)
    # Safe execution: argument list (never a shell string), captured output, hard timeout.
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    except subprocess.TimeoutExpired:
        return False, "kicad-cli timed out"
    except OSError as e:
        return False, "could not start kicad-cli: %s" % e
    if not os.path.exists(out_json):
        return False, "kicad-cli did not write a report. Output: " + (r.stdout + r.stderr).strip()[:500]
    return True, "report written to " + out_json
