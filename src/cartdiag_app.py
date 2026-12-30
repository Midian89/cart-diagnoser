"""Cart Diagnoser desktop entry point (PyInstaller target).

Modes:
  (no args)            launch the desktop GUI
  --gui-smoke          open the GUI, write gui-smoke-ok.txt beside
                       the app home after 4 s of event loop, close
  --headless-diagnose DUMP [--out FILE]
                       run the diagnosis pipeline (the same one the
                       GUI uses) without a display; prints the text
                       report and also writes it to --out or to
                       headless-diagnose.txt beside the app home.
                       This is how the packaged executable is
                       verified on a machine with no interactive
                       session available.
"""

import sys
from pathlib import Path


def headless_diagnose(dump_path, out_path=None):
    from pathlib import Path as _Path

    from cartdiag import cli, gui, journey, startup

    home = gui.ensure_runtime_files()
    # Round 3, item 7: a missing or corrupted dataset is reported
    # explicitly -- prepare_home quarantines a corrupt DB (with the
    # quarantine path in the startup report and the startup log)
    # instead of crashing or silently producing a wrong answer.
    prep = startup.prepare_home(home)
    startup.write_startup_log(home, prep)
    for prob in prep["problems"]:
        if prob["code"] == "dataset_corrupt":
            print("[dataset] %s" % prob["message"], file=sys.stderr)
    try:
        conn = cli.ensure_db(home / "data" / "cartdiag.db")
    except Exception as exc:  # noqa: BLE001 -- explicit, not a crash
        print("[dataset] dataset unavailable: %s: %s"
              % (type(exc).__name__, exc), file=sys.stderr)
        return 3
    try:
        # Round 3, item 1: the headless path runs the SAME
        # one-action journey as the GUI (validate -> preserve ->
        # case -> analysis -> visual -> report -> case save ->
        # summary); the text report file keeps its established
        # meaning for verification scripts.
        outcome = journey.diagnose_dump_file(
            conn, _Path(dump_path), home)
    finally:
        conn.close()
    out = Path(out_path) if out_path else \
        home / "headless-diagnose.txt"
    if outcome["result"] is None:
        out.write_text(outcome["summary_text"])
        print(outcome["summary_text"], end="")
        print("[headless-diagnose] acquisition outcome, no "
              "diagnosis ran", file=sys.stderr)
        return 4
    text = outcome["report_text"] or ""
    out.write_text(text)
    print(text, end="")
    print(outcome["summary_text"], end="")
    print(f"\n[headless-diagnose] report written to {out}",
          file=sys.stderr)
    return 0


def build_info():
    """Print the release identity (app/engine/schema versions and,
    when a dataset exists, its release + DAT hash) as JSON."""
    import json

    from cartdiag import cli, gui, releaseinfo, startup

    home = gui.ensure_runtime_files()
    prep = startup.prepare_home(home)
    startup.write_startup_log(home, prep)
    conn = None
    try:
        conn = cli.ensure_db(home / "data" / "cartdiag.db")
        info = releaseinfo.build_info(conn)
    finally:
        if conn is not None:
            conn.close()
    text = json.dumps(info, indent=2)
    # A windowed exe has no console: persist the identity in the
    # app home as well as printing it (release manifest source).
    try:
        (home / "build-info.json").write_text(text + "\n",
                                              encoding="utf-8")
    except OSError:
        pass
    print(text)
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--build-info" in argv:
        return build_info()
    if "--headless-diagnose" in argv:
        i = argv.index("--headless-diagnose")
        dump = argv[i + 1]
        out = None
        if "--out" in argv:
            out = argv[argv.index("--out") + 1]
        return headless_diagnose(dump, out)
    if "--gui-state" in argv:
        # Round 1 visual-state harness: drive the real window into
        # one named state for screenshot capture (see guiharness).
        from cartdiag import guiharness
        return guiharness.main(argv)
    from cartdiag import gui
    gui.main(argv)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
