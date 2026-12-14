#!/usr/bin/env python3
"""verify_pcb.py - rebuild copper pours and run strict DRC on an EasyEDA Pro project.

Opens a headless session, runs scripts/verify_pcb.js against it, closes the session, and
prints one JSON report. This is the "did the board actually get built" check that
`ok:true` alone cannot answer.

Usage
    python scripts/verify_pcb.py --project "C:/path/Board/Board.eprj3"
    python scripts/verify_pcb.py --project "..." --out drc.json --pcb-name PCB2
    python scripts/verify_pcb.py --project "..." --keep-session

Exit codes
    0  DRC passed with no caveats
    1  DRC failed, or DRC passed but the copper rebuild failed / the result was incomplete
    2  the run itself could not complete (CLI missing, session failed, timeout)

Why this exists instead of a shell one-liner
    * PowerShell swallows this CLI's stdout on variable assignment and redirection;
      subprocess with byte-level UTF-8 decoding does not.
    * A `--timeout` expiry does not cancel the code inside the editor. The session is
      left behind and must be closed by id, so the id is captured before the invoke.
    * Windows argument quoting through a shell mangles paths with spaces and CJK.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

HERE = Path(__file__).resolve().parent
DEFAULT_JS = HERE / "verify_pcb.js"

# `open --path` accepts these; .epro2 is deliberately absent (see PLAYBOOK.md).
SUPPORTED_PROJECT_EXTS = {".eprj", ".eprj2", ".eprj3", ".elib"}

EXIT_OK = 0
EXIT_CAVEAT = 1
EXIT_BROKEN = 2


def find_cli(explicit: Optional[str] = None) -> Optional[str]:
    """Locate the CLI: explicit flag, then PATH, then the Windows uninstall registry.

    The install directory is chosen by the user, so there is no fixed path to guess. An
    earlier version of this function enumerated `D:/`, `C:/`, `E:/` and a handful of vendor
    directory names; that finds a default install and silently misses everything else, which
    is worse than not looking at all. The uninstall registry records the real location for
    every installer that writes one, and costs one query.

    POSIX has no equivalent registry, so there the order ends at PATH and the caller is told
    to pass `--cli` explicitly (see the error message in main()).
    """
    if explicit:
        return explicit if Path(explicit).exists() else None

    for name in ("lceda-pro", "easyeda-pro"):
        found = shutil.which(name)
        if found:
            return found

    if os.name == "nt":
        found = _find_cli_windows_registry()
        if found:
            return found

    return None


def _find_cli_windows_registry() -> Optional[str]:
    """Read InstallLocation from the uninstall keys. No third-party dependencies."""
    try:
        import winreg
    except ImportError:  # not Windows, or a stripped build
        return None

    roots = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]
    vendor_re = re.compile(r"EasyEDA|嘉立创EDA|立创EDA|LCEDA", re.IGNORECASE)

    for hive, subkey in roots:
        try:
            key = winreg.OpenKey(hive, subkey)
        except OSError:
            continue
        with key:
            index = 0
            while True:
                try:
                    child_name = winreg.EnumKey(key, index)
                except OSError:
                    break
                index += 1
                try:
                    child = winreg.OpenKey(key, child_name)
                except OSError:
                    continue
                with child:
                    display = _reg_value(child, "DisplayName")
                    location = _reg_value(child, "InstallLocation")
                if not display or not location or not vendor_re.search(display):
                    continue
                for exe in ("lceda-pro.exe", "easyeda-pro.exe"):
                    candidate = Path(location) / exe
                    if candidate.exists():
                        return str(candidate)
    return None


def _reg_value(key, name: str) -> Optional[str]:
    """Read one string value, or None if it is missing or not a string."""
    import winreg

    try:
        value, kind = winreg.QueryValueEx(key, name)
    except OSError:
        return None
    if kind != winreg.REG_SZ or not isinstance(value, str):
        return None
    return value


def run_cli(cli: str, args: List[str], timeout: float) -> Dict[str, Any]:
    """Run one CLI command and decode its JSON envelope.

    Never goes through a shell: on Windows that is where CJK paths and quoting die, and
    PowerShell is where stdout disappears entirely.
    """
    started = time.time()
    try:
        proc = subprocess.run(
            [cli, *args],
            capture_output=True,
            timeout=timeout,
            stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired:
        return {
            "ok": False,
            "error": "subprocess_timeout",
            "detail": "the CLI itself did not return within %.0fs" % timeout,
            "durationMs": int((time.time() - started) * 1000),
        }
    except OSError as exc:
        return {"ok": False, "error": "spawn_failed", "detail": str(exc),
                "durationMs": int((time.time() - started) * 1000)}

    stdout = proc.stdout.decode("utf-8", errors="replace").strip()
    stderr = proc.stderr.decode("utf-8", errors="replace").strip()

    parsed: Any = None
    if stdout:
        try:
            parsed = json.loads(stdout)
        except json.JSONDecodeError:
            parsed = None

    return {
        "ok": bool(isinstance(parsed, dict) and parsed.get("ok") is True),
        "returncode": proc.returncode,
        "json": parsed,
        "stdout_tail": stdout[-2000:] if parsed is None else None,
        "stderr_tail": stderr[-2000:] or None,
        "durationMs": int((time.time() - started) * 1000),
    }


def open_project(cli: str, project: Path, timeout: float) -> Dict[str, Any]:
    ext = project.suffix.lower()
    if ext not in SUPPORTED_PROJECT_EXTS:
        return {
            "ok": False,
            "error": "unsupported_extension",
            "detail": "open --path accepts %s; %s is not among them. Convert or export the "
                      "project to .eprj3 first." % (sorted(SUPPORTED_PROJECT_EXTS), ext or "(none)"),
        }
    if not project.exists():
        return {"ok": False, "error": "not_found", "detail": "no such project entry file: %s" % project}
    return run_cli(cli, ["open", "--path", project.as_posix(), "--headless", "true"], timeout)


def close_session(cli: str, session_id: str, destroy: bool = True) -> Dict[str, Any]:
    args = ["session", "close", "--session", session_id]
    if destroy:
        args.append("--destroy")
    return run_cli(cli, args, timeout=60)


def abort_session(cli: str, session_id: str) -> Dict[str, Any]:
    """Last resort when close hangs: drops the session even if the window is stuck."""
    return run_cli(cli, ["session", "abort", "--session", session_id], timeout=60)


def verify(
    project: Path,
    cli_path: Optional[str],
    js_path: Path,
    pcb_name: Optional[str],
    invoke_timeout_ms: int,
    keep_session: bool,
    no_rebuild: bool,
) -> Dict[str, Any]:
    report: Dict[str, Any] = {
        "tool": "verify_pcb.py",
        "project": str(project),
        "client": None,
        "session": None,
        "result": None,
        "verdict": "not_run",
        "errors": [],
        "warnings": [],
    }

    cli = find_cli(cli_path)
    if not cli:
        report["errors"].append(
            "no lceda-pro / easyeda-pro executable found; pass --cli <path>, or ask the user "
            "to install the desktop client (do not install it yourself)"
        )
        report["verdict"] = "no_client"
        return report
    report["client"] = {"path": cli}

    # --help prints a version line plus usage text, not a JSON envelope, so it is read
    # raw. This is also the cheapest proof that the executable is the right one.
    try:
        help_proc = subprocess.run([cli, "--help"], capture_output=True, timeout=60)
        text = help_proc.stdout.decode("utf-8", errors="replace").strip().splitlines()
        report["client"]["versionLine"] = text[0] if text else None
    except (OSError, subprocess.SubprocessError):
        report["client"]["versionLine"] = None

    opened = open_project(cli, project, timeout=180)
    if not opened.get("ok"):
        report["errors"].append({"stage": "open", "detail": opened})
        report["verdict"] = "open_failed"
        return report

    session_id = str(((opened.get("json") or {}).get("value") or {}).get("sessionId") or "")
    if not session_id:
        report["errors"].append({"stage": "open", "detail": "no value.sessionId in the response"})
        report["verdict"] = "open_failed"
        return report
    report["session"] = {"id": session_id, "openedInMs": opened.get("durationMs")}

    args_obj: Dict[str, Any] = {"waitMs": max(30000, invoke_timeout_ms // 2)}
    if pcb_name:
        args_obj["pcbName"] = pcb_name
    if no_rebuild:
        args_obj["rebuild"] = False

    invoke_args = [
        "invoke",
        "--session", session_id,
        "--code-file", js_path.as_posix(),
        "--args", json.dumps(args_obj, ensure_ascii=False),
        "--timeout", str(invoke_timeout_ms),
    ]
    invoked = run_cli(cli, invoke_args, timeout=invoke_timeout_ms / 1000.0 + 120)

    if invoked.get("json") and invoked["json"].get("ok"):
        report["result"] = invoked["json"].get("value")
        report["verdict"] = (report["result"] or {}).get("verdict", "unknown")
    else:
        err = (invoked.get("json") or {}).get("error") if invoked.get("json") else None
        report["errors"].append({"stage": "invoke", "error": err, "detail": invoked})
        report["verdict"] = "invoke_failed"
        if err and isinstance(err, dict) and err.get("code") == "REQUEST_TIMEOUT":
            report["warnings"].append(
                "the invoke timed out but the code inside the editor keeps running; the session "
                "is being closed, and any half-applied pour rebuild is not rolled back. Re-run "
                "with a larger --invoke-timeout instead of assuming nothing happened."
            )

    if keep_session:
        report["session"]["leftOpen"] = True
        report["warnings"].append("session left open on request: close it with "
                                  "`session close --session %s --destroy`" % session_id)
    else:
        closed = close_session(cli, session_id, destroy=True)
        report["session"]["closed"] = closed.get("ok", False)
        if not closed.get("ok"):
            aborted = abort_session(cli, session_id)
            report["session"]["aborted"] = aborted.get("ok", False)
            if not aborted.get("ok"):
                report["warnings"].append("session %s could not be closed or aborted" % session_id)

    return report


def exit_code_for(report: Dict[str, Any]) -> int:
    verdict = report.get("verdict")
    if verdict == "drc_passed":
        return EXIT_OK
    if verdict == "drc_failed" or verdict == "drc_passed_with_caveats":
        return EXIT_CAVEAT
    return EXIT_BROKEN


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Rebuild copper pours and run strict DRC on an EasyEDA Pro project."
    )
    parser.add_argument("--project", required=True, type=Path,
                        help="project entry file (.eprj3 / .eprj2 / .eprj)")
    parser.add_argument("--cli", default=None, help="path to lceda-pro / easyeda-pro")
    parser.add_argument("--js", default=DEFAULT_JS, type=Path, help="the invoke payload")
    parser.add_argument("--pcb-name", default=None, help="verify this PCB when the project has several")
    parser.add_argument("--invoke-timeout", type=int, default=300000,
                        help="invoke budget in ms (default 300000; pour rebuild is slow)")
    parser.add_argument("--out", default=None, help="write the JSON report here")
    parser.add_argument("--keep-session", action="store_true",
                        help="do not close the session (leaks a window; debugging only)")
    parser.add_argument("--no-rebuild", action="store_true",
                        help="skip the pour rebuild and run DRC against existing pours")
    args = parser.parse_args(argv)

    if not args.js.exists():
        print("error: invoke payload not found: %s" % args.js, file=sys.stderr)
        return EXIT_BROKEN

    report = verify(
        project=args.project,
        cli_path=args.cli,
        js_path=args.js,
        pcb_name=args.pcb_name,
        invoke_timeout_ms=args.invoke_timeout,
        keep_session=args.keep_session,
        no_rebuild=args.no_rebuild,
    )
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        # --out is machine-readable: UTF-8 with BOM so PowerShell 5.1 and Excel both
        # read CJK paths correctly instead of falling back to the ANSI code page.
        out.write_text(text + "\n", encoding="utf-8-sig")
        print("wrote %s (verdict=%s)" % (out, report["verdict"]))
    else:
        # Console output is often a GBK terminal on Windows; never let it crash the run.
        sys.stdout.reconfigure(errors="replace")
        print(text)
    return exit_code_for(report)


if __name__ == "__main__":
    sys.exit(main())
