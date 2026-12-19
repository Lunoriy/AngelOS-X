"""Local checks for AngelOS shell modules (run with PYTHONPATH=shell dir)."""
import io
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SHELL = os.path.dirname(HERE)
sys.path.insert(0, SHELL)
import wingline  # noqa: E402
from wingline import Wingline  # noqa: E402
from angel_colors import Style, mix_linear, hex_to_rgb  # noqa: E402


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t

    def advance(self, dt):
        self.t += dt


def plain(cells):
    return "".join(c.glyph for c in cells or [])


def test_layout_widths():
    clk = Clock()
    buf = io.StringIO()
    wl = Wingline(stream=buf, width=100, clock=clk, mode="color", depth="truecolor",
                  ascii=False, reduced_motion=False, live=True)
    wl.phase_start("Downloading", "Firefox", total=75.0, unit="MiB")
    clk.advance(0.35)
    wl.update(done=3.0)
    clk.advance(0.35)
    line = plain(wl.bar_frame(clk.t))
    assert line.startswith("● Downloading Firefox"), line
    assert line.endswith("MiB/s"), line
    assert len(line) <= 99
    clk.advance(1.0)
    wl.update(done=21.0)
    clk.advance(0.3)
    line = plain(wl.bar_frame(clk.t))
    assert "28%" in line, line
    assert "left" in line or "estimating" in line, line
    # 24-cell track: 6 full, 1 half, 17 empty at 28%.
    assert "━━━━━━╸─────────────────" in line, line
    # Narrow terminals degrade and keep percent/ETA.
    expected_prefix = {40: "", 20: "", 10: "● 28%"}
    for w in (80, 60, 40, 30, 20, 10):
        wl._fixed_width = w
        clk.advance(0.3)
        text = plain(wl.bar_frame(clk.t))
        assert len(text) <= w - 1, (w, text, len(text))
        assert "28%" in text, (w, text)
        if w == 10:
            assert text.startswith("● 28%"), (w, text)
    wl._fixed_width = 100


def test_unknown_total_lens():
    clk = Clock()
    buf = io.StringIO()
    wl = Wingline(stream=buf, width=100, clock=clk, mode="color", depth="truecolor",
                  ascii=False, reduced_motion=False, live=True)
    wl.phase_start("Verifying", "Firefox", total=None, step="Checking signature")
    clk.advance(0.5)
    line = plain(wl.bar_frame(clk.t))
    assert "--%" in line and "ETA --" in line and "Checking signature" in line, line
    assert "╺" in line and "╸" in line, line


def test_ascii_and_mono():
    clk = Clock()
    buf = io.StringIO()
    wl = Wingline(stream=buf, width=100, clock=clk, mode="mono", depth="16",
                  ascii=True, reduced_motion=False, live=True)
    wl.phase_start("Downloading", "Firefox", total=75.0, unit="MiB")
    clk.advance(0.4)
    wl.update(done=21.0)
    clk.advance(0.4)
    text = plain(wl.bar_frame(clk.t))
    assert text.startswith("* Downloading Firefox"), text
    assert "=" in text and ">" in text and "." in text, text
    for c in wl.bar_frame(clk.t):
        if c.ansi16 is not None:
            assert c.ansi16 in wingline.ANSI16["mono"].values() or c.ansi16 == 97


def test_finish_and_receipt():
    clk = Clock()
    buf = io.StringIO()
    wl = Wingline(stream=buf, width=100, clock=clk, mode="color", depth="truecolor",
                  ascii=False, reduced_motion=False, live=True)
    wl.phase_start("Downloading", "Firefox", total=75.0, unit="MiB")
    clk.advance(18.0)
    wl.update(done=75.0)
    wl.phase_start("Verifying", "Firefox", total=None, step="Checking signature")
    wl.finish()
    clk.advance(wingline.FINISH_TOTAL + 0.01)
    receipt = plain(wl.receipt_frame())
    assert receipt.startswith("✓ Downloaded  Firefox"), receipt
    assert "75 MiB in 18s" in receipt, receipt
    # Error keeps the bar at the current position and is honest.
    clk2 = Clock()
    wl2 = Wingline(stream=io.StringIO(), width=100, clock=clk2, mode="color", depth="truecolor",
                   ascii=False, reduced_motion=False, live=True)
    wl2.phase_start("Downloading", "Firefox", total=75.0, unit="MiB")
    clk2.advance(1.0)
    wl2.update(done=49.0)
    clk2.advance(0.3)
    wl2.fail("download stopped at 49 / 75 MiB: connection reset")
    errline = plain(wl2.bar_frame(clk2.t))
    assert errline.startswith("✗ Downloading") or errline.startswith("●"), errline
    assert errline.count("━") + errline.count("╸") <= 24
    clk2.advance(wingline.ERROR_HOLD + 0.01)
    assert plain(wl2.receipt_frame()).startswith("✗ Failed      Firefox"), plain(wl2.receipt_frame())
    # Unknown total receipt after run
    assert wl2.receipt_frame()[0].glyph == "✗"


def test_tip_monotone_and_reduced_motion():
    clk = Clock()
    wl = Wingline(stream=io.StringIO(), width=100, clock=clk, mode="color", depth="truecolor",
                  ascii=False, reduced_motion=False, live=True)
    wl.phase_start("Downloading", "X", total=100.0, unit="MiB")
    clk.advance(0.5)
    wl.update(done=50.0)
    xs = []
    for _ in range(10):
        clk.advance(0.03)
        xs.append(wl._tip_cells(clk.t, 24))
    assert all(b >= a - 1e-9 for a, b in zip(xs, xs[1:])), xs
    assert all(x <= 12.0 + 1e-9 for x in xs), xs
    clk2 = Clock()
    wlr = Wingline(stream=io.StringIO(), width=100, clock=clk2, mode="color", depth="truecolor",
                   ascii=False, reduced_motion=True, live=True)
    wlr.phase_start("Downloading", "X", total=100.0, unit="MiB")
    clk2.advance(0.5)
    wlr.update(done=33.3)
    vals = []
    for _ in range(6):
        clk2.advance(0.05)
        vals.append(wlr._tip_cells(clk2.t, 24))
    assert all(v * 2 == int(v * 2) for v in vals), vals


def test_color_mix_linear():
    a = hex_to_rgb("#2A3040")
    b = hex_to_rgb("#8EC5FF")
    mid = mix_linear(a, b, 0.5)
    assert all(0 <= c <= 1 for c in mid)
    assert mix_linear(a, b, 0) == a
    assert all(abs(x - y) < 1e-9 for x, y in zip(mix_linear(a, b, 1), b))


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
    print("ALL OK")
