"""Wingline CLI: demo, download and run subcommands."""
from __future__ import annotations

from wingline_base import *  # noqa: F401,F403
from wingline import Wingline

# ── CLI helpers ─────────────────────────────────────────────────────────────
def _parse_size_unit(n_bytes: float) -> tuple[float, str]:
    for unit, div in (("GiB", 1024 ** 3), ("MiB", 1024 ** 2), ("KiB", 1024)):
        if n_bytes >= div:
            return n_bytes / div, unit
    return n_bytes, "B"


def _run_loop(wl: Wingline, stop_event: threading.Event, every: float | None = None):
    interval = every if every is not None else 1.0 / max(1.0, wl.fps)
    try:
        while not stop_event.is_set():
            wl.refresh()
            if wl.state == "committed":
                return
            time.sleep(min(interval, 0.05 if interval > 0.05 else interval))
        wl.refresh()
        if wl.state == "committed":
            return
    except KeyboardInterrupt:
        wl.cancel()
    finally:
        if wl.state in ("finishing", "done") and not wl.receipt_is_due(wl.clock()):
            # let finish sequence play out
            end = wl._finish_start + (0.0 if wl.reduced_motion else FINISH_TOTAL)
            while wl.clock() < end:
                wl.refresh()
                time.sleep(0.01)
        wl.finish_line()


def cmd_demo(args) -> int:
    wl = Wingline(width=args.width, mode=args.color_mode, ascii=args.ascii,
                  reduced_motion=args.reduced_motion, live=not args.no_tty,
                  depth=args.depth, fps=args.fps)
    stop = threading.Event()
    runner = threading.Thread(target=_run_loop, args=(wl, stop), daemon=True)
    runner.start()
    try:
        total = 75.0
        wl.phase_start("Downloading", "Firefox", total=total, unit="MiB")
        for i in range(1, 29):
            if stop.is_set():
                break
            wl.update(done=total * i / 28.0, step="")
            time.sleep(0.04 if not args.fast else 0.002)
        wl.phase_start("Verifying", "Firefox", total=None, unit="", step="Checking signature")
        time.sleep(0.35 if not args.fast else 0.01)
        wl.finish()
        while wl.state != "committed":
            time.sleep(0.02)
    except KeyboardInterrupt:
        wl.cancel()
    stop.set()
    runner.join(timeout=2)
    wl.finish_line()
    return 0


def cmd_download(args) -> int:
    url, dest = args.url, args.dest
    wl = Wingline(width=args.width, mode=args.color_mode, ascii=args.ascii,
                  reduced_motion=args.reduced_motion, live=not args.no_tty,
                  depth=args.depth, fps=args.fps)
    stop = threading.Event()
    runner = threading.Thread(target=_run_loop, args=(wl, stop), daemon=True)
    runner.start()
    ok = False
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "angel-wingline/1.0"})
        with urllib.request.urlopen(req) as resp:
            length = resp.headers.get("Content-Length")
            total_bytes = float(length) if length and length.isdigit() else None
            if total_bytes is not None:
                total, unit = _parse_size_unit(total_bytes)
                wl.phase_start("Downloading", os.path.basename(dest) or url, total=total, unit=unit)
            else:
                wl.phase_start("Downloading", os.path.basename(dest) or url, total=None, unit="", step="Receiving")
            done_bytes = 0
            with open(dest + ".part", "wb") as fh:
                while True:
                    if stop.is_set():
                        wl.cancel()
                        return 130
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    fh.write(chunk)
                    done_bytes += len(chunk)
                    if total_bytes is not None:
                        dw, u = _parse_size_unit(done_bytes)
                        wl.update(done=dw, unit=u)
                    else:
                        wl.update(step=f"{done_bytes / 1024 / 1024:.1f} MiB")
        if stop.is_set():
            wl.cancel()
            return 130
        if total_bytes is not None:
            total, unit = _parse_size_unit(total_bytes)
            wl.update(done=total)
        os.replace(dest + ".part", dest)
        wl.finish()
        ok = True
    except KeyboardInterrupt:
        wl.cancel()
    except Exception as exc:  # noqa: BLE001
        try:
            if os.path.exists(dest + ".part"):
                os.remove(dest + ".part")
        except OSError:
            pass
        wl.fail(f"download stopped at {wl._fmt_num(wl.phase.done)} / {wl._fmt_num(wl.phase.total or 0)} {wl.phase.unit}: {exc}")
    finally:
        if ok:
            deadline = time.monotonic() + 1.0
            while wl.state != "committed" and time.monotonic() < deadline:
                time.sleep(0.02)
        stop.set()
        runner.join(timeout=2)
        wl.finish_line()
    return 0 if ok else 1


def cmd_run(args) -> int:
    cmd = args.command
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        sys.stderr.write("angel-wingline run: missing command after --\n")
        return 2
    total = args.total
    unit = args.unit or ""
    wl = Wingline(width=args.width, mode=args.color_mode, ascii=args.ascii,
                  reduced_motion=args.reduced_motion, live=not args.no_tty,
                  depth=args.depth, fps=args.fps)
    stop = threading.Event()
    runner = threading.Thread(target=_run_loop, args=(wl, stop), daemon=True)
    runner.start()
    # A wrapped command cannot report measured progress: keep the bar honest
    # (unknown total -> lens) instead of inventing numbers.
    wl.phase_start(args.phase, args.subject, total=None,
                   unit="", step=args.step or "")
    proc = None
    try:
        if wl.live:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True, bufsize=1)
            assert proc.stdout is not None
            for line in proc.stdout:
                line = line.rstrip("\n")
                if line:
                    wl.log(line)
            rc = proc.wait()
        else:
            # Pipes/logs: renderer emits phase lines + result on stderr only;
            # the wrapped command keeps its own stdout/stderr untouched.
            proc = subprocess.Popen(cmd)
            rc = proc.wait()
        if rc == 0:
            wl.finish(text=args.step or "finished")
        elif rc < 0:
            wl.cancel()
        else:
            wl.fail(f"{cmd[0]} exited with code {rc}")
        deadline = time.monotonic() + 2.0
        while wl.state != "committed" and time.monotonic() < deadline:
            time.sleep(0.02)
        return rc if rc >= 0 else 130
    except KeyboardInterrupt:
        if proc and proc.poll() is None:
            proc.terminate()
        wl.cancel()
        return 130
    except FileNotFoundError:
        wl.fail(f"command not found: {cmd[0]}")
        return 127
    finally:
        stop.set()
        try:
            runner.join(timeout=1)
        except RuntimeError:
            pass
        wl.finish_line()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="angel-wingline", description="Wingline progress renderer")
    ap.add_argument("--mode", "--color-mode", dest="color_mode", choices=["color", "mono"], default=None)
    ap.add_argument("--depth", choices=["truecolor", "256", "16", "none"], default=None)
    ap.add_argument("--ascii", action="store_true")
    ap.add_argument("--reduced-motion", action="store_true")
    ap.add_argument("--no-tty", action="store_true", help="emit phase lines and receipt only")
    ap.add_argument("--width", type=int, default=None)
    ap.add_argument("--fps", type=float, default=None)
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("demo", help="demo download")
    d.add_argument("--fast", action="store_true")
    d.set_defaults(func=cmd_demo)
    dl = sub.add_parser("download", help="download a URL with Wingline")
    dl.add_argument("url")
    dl.add_argument("dest")
    dl.set_defaults(func=cmd_download)
    r = sub.add_parser("run", help="run a command under Wingline")
    r.add_argument("--phase", default="Applying")
    r.add_argument("--subject", default="Task")
    r.add_argument("--total", type=float, default=None)
    r.add_argument("--unit", default="")
    r.add_argument("--step", default="")
    r.add_argument("command", nargs=argparse.REMAINDER)
    r.set_defaults(func=cmd_run)
    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BrokenPipeError:
        sys.exit(0)
