#!/usr/bin/env python3
"""Tests for the shared AngelOS! glass scale (angel_glass.py).

The scale is the single source. This test checks the scale itself and that
the consumers still agree with it:
  * bar, control center and launcher CSS (alpha, radii, spacing, type)
  * Angel Player (angelvd) and AngelOS VLC (angelvlc) CSS
  * OSD pill (sizing, 1.2 s visibility, commands, parsers)
  * Hyprland conf/glass.lua, appearance.lua, rules.lua and keybinds.lua
  * kitty (angel-glass.conf include order), hyprlock, yazi theme
  * shell fallback values in angel-core-lib.sh

Exit status is 1 when a check fails.
"""

from __future__ import annotations

import importlib.util
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AIROOT = ROOT / "packages" / "angelos-suite" / "rootfs"
SHARE = AIROOT / "usr" / "share" / "angelos"
SKEL = AIROOT / "etc" / "skel" / ".config"
GLASS_PY = SHARE / "angel_glass.py"

failures = 0
total = 0


def check(name: str, condition: bool, detail: str = "") -> None:
    global failures, total
    total += 1
    if condition:
        print(f"ok   {name}")
    else:
        failures += 1
        print(f"FAIL {name}{': ' + detail if detail else ''}")


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def css_blocks(css: str) -> dict[str, str]:
    """Map selector -> declaration body for simple one-level GTK CSS."""
    out: dict[str, str] = {}
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    for match in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
        selector = " ".join(match.group(1).split())
        out[selector] = match.group(2)
    return out


def nounit_pt(css: str) -> bool:
    return not re.search(r"\d+(?:\.\d+)?pt\b", css)


def main() -> int:
    glass = load("angel_glass_under_test", GLASS_PY)
    ornate = load("angel_osd_under_test", SHARE / "osd" / "osd.py")
    bar_theme = load("angel_bar_theme_under_test", SHARE / "bar" / "bar_theme.py")
    launcher_theme = load("angel_launcher_theme_under_test", SHARE / "launcher" / "launcher_theme.py")
    vd_colors = load("angel_vd_colors_under_test", SHARE / "angelvd" / "angel_colors.py")
    vlc_palette = load("angel_vlc_palette_under_test", SHARE / "angelvlc" / "palette.py")

    # --- The scale itself ---------------------------------------------------
    check("glass: scale is the shared module", hasattr(glass, "SHELL_ALPHA") and glass.__file__.endswith("angel_glass.py"))
    check("glass: shell alpha starts at 0.82", glass.SHELL_ALPHA == 0.82)
    check("glass: shell alpha ends at 0.86", glass.SHELL_ALPHA_END == 0.86)
    check("glass: overlays use 0.92", glass.OVERLAY_ALPHA == 0.92)
    start_effective = glass.compose(glass.SURFACE_BASE, glass.tint_alpha(glass.SURFACE_BASE, glass.SHELL_ALPHA))
    end_effective = glass.compose(glass.SURFACE_BASE, glass.tint_alpha(glass.SURFACE_BASE, glass.SHELL_ALPHA_END))
    check("glass: tint layer composes to 0.82 at the top",
          abs(start_effective - 0.82) < 1e-9, f"{start_effective}")
    check("glass: tint layer composes to 0.86 at the bottom",
          abs(end_effective - 0.86) < 1e-9, f"{end_effective}")
    check("glass: radii are window 12, control 8, panel 22",
          (glass.WINDOW, glass.CONTROL, glass.PANEL) == (12, 8, 22)
          and (glass.RADIUS_WINDOW, glass.RADIUS_CONTROL, glass.RADIUS_PANEL) == (12, 8, 22))
    check("glass: pill radius is fully round", glass.PILL >= 999)
    check("glass: blur is size 8, passes 3, neutral vibrancy",
          (glass.BLUR_SIZE, glass.BLUR_PASSES, glass.BLUR_VIBRANCY) == (8, 3, 0.0))
    check("glass: spacing scale is 4 / 8 / 12 / 16",
          tuple(glass.SPACINGS) == (4, 8, 12, 16))
    check("glass: typography scale is 12 / 13 / 14 / 16",
          tuple(glass.FONT_SIZES) == (12, 13, 14, 16))
    check("glass: motion stays between 120 and 200 ms",
          glass.MOTION_MIN_MS == 120 and glass.MOTION_MAX_MS == 200
          and 120 <= glass.FAST_MS <= glass.BASE_MS <= glass.SLOW_MS <= 200)
    check("glass: hyprland speeds map 120-200 ms to 1.2-2.0 deciseconds",
          all(1.2 <= speed <= 2.0 for speed in (
              glass.HYPR_GLOBAL, glass.HYPR_WINDOWS, glass.HYPR_WINDOWS_OUT,
              glass.HYPR_FADE, glass.HYPR_WORKSPACES, glass.HYPR_BORDER))
          and glass.HYPR_GLOBAL == 2.0 and glass.HYPR_WINDOWS_OUT == 1.6)
    check("glass: OSD stays visible for 1.2 s", glass.OSD_VISIBLE_MS == 1200)
    check("glass: kitty size is 80% x 70%",
          (glass.KITTY_WIDTH_PERCENT, glass.KITTY_HEIGHT_PERCENT) == (80, 70))
    check("glass: bar keeps its compact height",
          glass.BAR_HEIGHT == 30 and glass.BAR_MARGIN in glass.SPACINGS)
    check("glass: shell window opacity stays in 0.82-0.86, fullscreen 1.0",
          glass.OPACITY_SHELL == "0.86 override 0.82 override 1.0 override")
    cli = subprocess.run([sys.executable, str(GLASS_PY), "--check"], capture_output=True, text=True, timeout=30)
    check("glass: --check exits 0", cli.returncode == 0, cli.stderr)

    allowed_fonts = set(glass.FONT_SIZES)
    allowed_spacing = set(glass.SPACINGS)

    # --- Bar and control center CSS ----------------------------------------
    bar_palette = bar_theme.resolve_theme(mode="color", theme_name="preset", themes_dir=ROOT / "missing")
    bar_css = bar_theme.gtk_css(bar_palette)
    bar_blocks = css_blocks(bar_css)
    check("bar: loads the shared scale", Path(bar_theme.GLASS.__file__).resolve() == GLASS_PY,
          str(bar_theme.GLASS))
    check("bar: surface uses base 0.60 plus tint to 0.82-0.86",
          ".bar-box" in bar_blocks
          and "rgba(16,19,26,0.600)" in bar_blocks[".bar-box"]
          and "rgba(16,19,26,0.550)" in bar_blocks[".bar-box"]
          and "rgba(16,19,26,0.650)" in bar_blocks[".bar-box"],
          bar_blocks.get(".bar-box", ""))
    check("bar: panel uses the same glass tint", "rgba(16,19,26,0.600)" in bar_blocks.get(".panel", "")
          and "linear-gradient" in bar_blocks.get(".panel", ""))
    check("bar: bar pill, panels, tiles and controls use scale radii",
          "border-radius: 999px" in bar_blocks.get(".bar-box", "")
          and "border-radius: 22px" in bar_blocks.get(".panel", "")
          and "border-radius: 12px" in bar_blocks.get(".tile", "")
          and "border-radius: 8px" in bar_blocks.get(".bar-btn, .ws-btn", ""))
    check("bar: overlays (menus, popovers, dialogs) use 0.92",
          "rgba(16,19,26,0.920)" in bar_blocks.get("menu, popover, dialog", ""),
          bar_blocks.get("menu, popover, dialog", ""))
    bar_fonts = {int(v) for v in re.findall(r"font-size:\s*(\d+)px", bar_css)}
    check("bar: every font size is on the 12/13/14/16 scale", bar_fonts and bar_fonts <= allowed_fonts, str(bar_fonts))
    check("bar: base font is 13 px", "font-size: 13px" in bar_blocks.get("*", ""))
    check("bar: focus feedback lasts 120 ms", "120ms" in bar_css and "transition:" in bar_css)
    bar_paddings = [int(v) for v in re.findall(r"padding:\s*(\d+)px", bar_css)]
    check("bar: paddings are on the 4/8/12/16 scale", bool(bar_paddings) and set(bar_paddings) <= allowed_spacing,
          str(sorted(set(bar_paddings))))
    check("bar: no pt units remain", nounit_pt(bar_css))

    # --- Launcher CSS -------------------------------------------------------
    launcher_css = launcher_theme.gtk_css(launcher_theme.resolve_theme(mode="color", settings={}))
    launcher_blocks = css_blocks(launcher_css)
    check("launcher: loads the shared scale", Path(launcher_theme.GLASS.__file__).resolve() == GLASS_PY)
    check("launcher: panel uses glass tint to 0.82-0.86",
          "rgba(16,19,26,0.600)" in launcher_blocks.get(".launcher-panel", "")
          and "rgba(16,19,26,0.550)" in launcher_blocks.get(".launcher-panel", "")
          and "rgba(16,19,26,0.650)" in launcher_blocks.get(".launcher-panel", ""))
    check("launcher: panel radius is 22 px", "border-radius: 22px" in launcher_blocks.get(".launcher-panel", ""))
    check("launcher: search entry and preview are overlays at 0.92",
          "rgba(16,19,26,0.920)" in launcher_blocks.get(".search-entry", "")
          and "rgba(16,19,26,0.920)" in launcher_blocks.get(".preview", ""))
    check("launcher: controls use 8 px radius, preview uses 12 px",
          "border-radius: 8px" in launcher_blocks.get(".search-entry", "")
          and "border-radius: 8px" in launcher_blocks.get(".result-row", "")
          and "border-radius: 12px" in launcher_blocks.get(".preview", ""))
    launcher_fonts = {int(v) for v in re.findall(r"font-size:\s*(\d+)px", launcher_css)}
    check("launcher: every font size is on the 12/13/14/16 scale",
          launcher_fonts and launcher_fonts <= allowed_fonts, str(launcher_fonts))
    check("launcher: no pt units remain", nounit_pt(launcher_css))

    # --- Players ------------------------------------------------------------
    for label, module, mode in (("angelvd", vd_colors, "dawn"), ("angelvlc", vlc_palette, "dawn"),
                                ("angelvd mono", vd_colors, "mono"), ("angelvlc mono", vlc_palette, "mono")):
        palette = module.resolve_palette(mode)
        css = module.build_css(palette)
        check(f"{label}: loads the shared scale", Path(module.GLASS.__file__).resolve() == GLASS_PY)
        check(f"{label}: default glass alpha is 0.82 and radius is 12",
              palette.glass_alpha == 0.82 and palette.radius == 12, f"{palette.glass_alpha}/{palette.radius}")
        window_block = css_blocks(css).get("window.angelvd" if module is vd_colors else "window.angelvlc", "")
        check(f"{label}: window uses 0.82 glass and 12 px radius",
              re.search(r"0\.820\)", window_block) is not None and "border-radius: 12px" in window_block, window_block)
        check(f"{label}: panels are 22 px, controls 8 px",
              "border-radius: 22px" in css and "border-radius: 8px" in css
              and re.search(r"0\.8[246]0\)", css) is not None)
        check(f"{label}: overlays (toast/popover/entry) use 0.92", re.search(r"0\.920\)", css) is not None)
        fonts = {int(v) for v in re.findall(r"font-size:\s*(\d+)px", css)}
        check(f"{label}: font sizes use the px scale only", fonts and fonts <= allowed_fonts and nounit_pt(css), str(fonts))
        check(f"{label}: spacing uses the 4/8/12/16 scale",
              {int(v) for v in re.findall(r"padding:\s*(\d+)px", css)} <= allowed_spacing,
              str(sorted({int(v) for v in re.findall(r'padding:\s*(\d+)px', css)})))

    # --- OSD ----------------------------------------------------------------
    osd_css = ornate.osd_css(bar_theme.resolve_theme(mode="color", theme_name="preset", themes_dir=ROOT / "missing"))
    osd_blocks = css_blocks(osd_css)
    check("osd: reads the shared scale", ornate.GLASS is glass or ornate.GLASS.__file__ == str(GLASS_PY))
    check("osd: pill uses overlay 0.92", "rgba(16,19,26,0.920)" in osd_blocks.get(".osd-pill", ""))
    check("osd: pill is fully round (999 px)", "border-radius: 999px" in osd_blocks.get(".osd-pill", ""))
    check("osd: text and icon use the scale type",
          "font-size: 16px" in osd_blocks.get(".osd-icon", "")
          and "font-size: 13px" in osd_blocks.get(".osd-text", ""))
    check("osd: padding uses scale spacing",
          "padding: 8px 16px" in osd_blocks.get(".osd-pill", ""))
    check("osd: visible 1.2 s comes from the scale", ornate.GLASS.OSD_VISIBLE_MS == 1200)
    check("osd: reveal uses 160 ms from the scale", ornate.GLASS.REVEAL_MS == 160)
    check("osd: namespace is angelos-osd", ornate.NAMESPACE == "angelos-osd")
    check("osd: volume commands are wpctl",
          ornate.build_commands("volume", "up") == [["wpctl", "set-volume", "-l", "1", "@DEFAULT_AUDIO_SINK@", "5%+"]]
          and ornate.build_commands("volume", "down") == [["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "5%-"]]
          and ornate.build_commands("volume", "mute") == [["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"]])
    check("osd: brightness commands are brightnessctl",
          ornate.build_commands("brightness", "up") == [["brightnessctl", "set", "5%+"]]
          and ornate.build_commands("brightness", "down") == [["brightnessctl", "set", "5%-"]])
    check("osd: volume parser", ornate.parse_volume("Volume: 0.42\n") == (42, False)
          and ornate.parse_volume("Volume: 0.10 [MUTED]\n") == (10, True))
    check("osd: brightness parser", ornate.parse_brightness("intel_backlight,backlight,500,1000,50%\n") == 50)
    check("osd: describe labels", ornate.describe("volume", 40, False) == ("\uf028", "Volume 40%", 40)
          and ornate.describe("volume", 40, True) == ("\uf026", "Muted", 0)
          and ornate.describe("brightness", 70) == ("\uf185", "Brightness 70%", 70))
    selftest = subprocess.run([sys.executable, str(SHARE / "osd" / "osd.py"), "--selftest"],
                              capture_output=True, text=True, timeout=30)
    check("osd: --selftest passes", selftest.returncode == 0 and "ok" in selftest.stdout, selftest.stderr)
    launcher_bin = AIROOT / "usr" / "local" / "bin" / "angel-bar"
    launcher_text = launcher_bin.read_text(encoding="utf-8")
    check("osd: angel-bar is executable and routes --osd to osd.py",
          bool(launcher_bin.stat().st_mode & stat.S_IXUSR) and '"--osd"' in launcher_text
          and os.path.join("osd", "osd.py") and "import osd" in launcher_text)
    check("osd: osd package ships osd.py", (SHARE / "osd" / "osd.py").is_file())
    check("osd: send_request returns False without a server",
          ornate.send_request("volume", "up", "/nonexistent/angel-osd-test.sock") is False)

    # --- Hyprland -----------------------------------------------------------
    hypr = SKEL / "hypr" / "conf"
    glass_lua = (hypr / "glass.lua").read_text(encoding="utf-8")
    check("hypr: conf/glass.lua equals the generated output", glass_lua == glass.render_lua(),
          "run python3 angel_glass.py --write lua conf/glass.lua")
    for key, value in (("shell_alpha", "0.82"), ("shell_alpha_end", "0.86"), ("overlay_alpha", "0.92"),
                       ("window_radius", "12"), ("control_radius", "8"), ("panel_radius", "22"),
                       ("blur_size", "8"), ("blur_passes", "3"), ("blur_vibrancy", "0.0"),
                       ("gap_in", "8"), ("gap_out", "16")):
        check(f"hypr: glass.lua {key} = {value}",
              re.search(rf"^\s*{key}\s*=\s*{re.escape(value)}\s*,?\s*$", glass_lua, re.M) is not None)
    check("hypr: glass.lua kitty size is 80% x 70%",
          'kitty_width = "80%"' in glass_lua and 'kitty_height = "70%"' in glass_lua)
    check("hypr: glass.lua animation speeds stay in 1.2-2.0 (120-200 ms)",
          all(1.2 <= float(v) <= 2.0 for v in re.findall(r"anim_\w+\s*=\s*([0-9.]+)", glass_lua)))
    appearance = (hypr / "appearance.lua").read_text(encoding="utf-8")
    for needle in ("gaps_in     = glass.gap_in", "gaps_out    = glass.gap_out",
                   "rounding       = glass.window_radius", "size     = glass.blur_size",
                   "passes   = glass.blur_passes", "vibrancy = glass.blur_vibrancy",
                   "range        = glass.shadow_range",
                   "speed = glass.anim_global", "speed = glass.anim_windows,",
                   "speed = glass.anim_windows_out", "speed = glass.anim_fade",
                   "speed = glass.anim_workspaces", "speed = glass.anim_border",
                   "popin \" .. glass.popin"):
        check(f"hypr: appearance.lua uses {needle.split('=')[0].strip()} from the scale", needle in appearance)
    check("hypr: appearance.lua requires conf/glass", 'require("conf/glass")' in appearance)
    check("hypr: appearance.lua has no loose rounding/blur/gap numbers",
          re.search(r"rounding\s*=\s*\d", appearance) is None
          and re.search(r"size\s*=\s*\d", appearance) is None
          and re.search(r"gaps_(?:in|out)\s*=\s*\d", appearance) is None)
    rules = (hypr / "rules.lua").read_text(encoding="utf-8")

    def rule_block(name: str) -> str:
        start = rules.find(f'name  = "{name}"')
        if start < 0:
            start = rules.find(f'name = "{name}"')
        open_at = rules.rfind("hl.window_rule({", 0, start)
        depth = 0
        for index in range(open_at, len(rules)):
            if rules[index] == "{":
                depth += 1
            elif rules[index] == "}":
                depth -= 1
                if depth == 0:
                    return rules[open_at:index + 1]
        return ""

    check("hypr: rules.lua requires conf/glass", 'require("conf/glass")' in rules)
    terminals = rule_block("angelos-terminals")
    check("hypr: kitty rule floats centered at 80% x 70%",
          "float    = true" in terminals and "center   = true" in terminals
          and "size     = { glass.kitty_width, glass.kitty_height }" in terminals, terminals)
    check("hypr: kitty rule rounds with the scale window radius",
          "rounding = glass.window_radius" in terminals)
    check("hypr: files rule stays tiled and glass", "float    = false" in rule_block("angelos-angel-files-glass")
          and "rounding = glass.window_radius" in rule_block("angelos-angel-files-glass"))
    firefox = rule_block("angelos-firefox-glass")
    check("hypr: firefox glass stays opaque (websites stay opaque)",
          'opacity  = "1.0 override 1.0 override 1.0 override"' in firefox)
    firefox_full = rule_block("angelos-firefox-fullscreen")
    check("hypr: firefox fullscreen is opaque without blur and rounding",
          "blur     = false" in firefox_full and "rounding = 0" in firefox_full
          and 'opacity  = "1.0 override 1.0 override 1.0 override"' in firefox_full)
    video_full = rule_block("angelos-video-fullscreen")
    check("hypr: fullscreen video is opaque without blur and rounding",
          "blur     = false" in video_full and "rounding = 0" in video_full
          and 'opacity  = "1.0 override 1.0 override 1.0 override"' in video_full
          and "angelvd" in video_full and "vlc" in video_full)
    check("hypr: VLC glass uses scale opacity and rounding",
          "opacity  = glass.opacity_shell" in rule_block("angelos-vlc-glass")
          and "rounding = glass.window_radius" in rule_block("angelos-vlc-glass"))
    bar_layer = rules.split("hl.layer_rule({", 1)[1]
    check("hypr: bar layer rule includes angelos-osd and uses scale ignore_alpha",
          "angelos-osd" in bar_layer and "ignore_alpha = glass.layer_ignore_alpha" in bar_layer)
    check("hypr: no loose glass rounding numbers in rules.lua",
          re.search(r"rounding\s*=\s*1[0-9]\b", rules) is None)

    keybinds = (hypr / "keybinds.lua").read_text(encoding="utf-8")
    check("hypr: Super+V toggles floating back to tiling",
          'hl.bind(mod .. " + V", hl.dsp.window.float({ action = "toggle" }))' in keybinds)
    check("hypr: volume keys go through the OSD pill",
          'XF86AudioRaiseVolume", hl.dsp.exec_cmd("angel-bar --osd volume up")' in keybinds
          and 'XF86AudioLowerVolume", hl.dsp.exec_cmd("angel-bar --osd volume down")' in keybinds
          and 'XF86AudioMute", hl.dsp.exec_cmd("angel-bar --osd volume mute")' in keybinds)
    check("hypr: brightness keys go through the OSD pill",
          'XF86MonBrightnessUp", hl.dsp.exec_cmd("angel-bar --osd brightness up")' in keybinds
          and 'XF86MonBrightnessDown", hl.dsp.exec_cmd("angel-bar --osd brightness down")' in keybinds)
    check("hypr: direct wpctl volume binds are gone", "wpctl set-volume" not in keybinds)

    # --- kitty --------------------------------------------------------------
    kitty_dir = SKEL / "kitty"
    kitty_conf = (kitty_dir / "kitty.conf").read_text(encoding="utf-8")
    kitty_glass = (kitty_dir / "angel-glass.conf").read_text(encoding="utf-8")
    check("kitty: angel-glass.conf equals the generated output", kitty_glass == glass.render_kitty_conf())
    check("kitty: kitty.conf includes angel-glass.conf",
          re.search(r"(?m)^include\s+angel-glass\.conf\s*$", kitty_conf) is not None)
    check("kitty: user transparency (angel-opacity.conf) is included after the scale",
          0 < kitty_conf.find("include angel-glass.conf") < kitty_conf.find("include angel-opacity.conf"))
    check("kitty: no loose font size, padding, opacity or blur in kitty.conf",
          re.search(r"(?m)^\s*(font_size|window_padding_width|background_opacity|background_blur)\b", kitty_conf) is None)
    check("kitty: scale has font 12 pt, padding 16, opacity 0.82, blur 8",
          re.search(r"(?m)^font_size\s+12\.0$", kitty_glass) is not None
          and re.search(r"(?m)^window_padding_width\s+16$", kitty_glass) is not None
          and re.search(r"(?m)^background_opacity\s+0\.82$", kitty_glass) is not None
          and re.search(r"(?m)^background_blur\s+8$", kitty_glass) is not None, kitty_glass)

    # --- hyprlock -----------------------------------------------------------
    hyprlock = (SKEL / "hypr" / "hyprlock.conf").read_text(encoding="utf-8")
    check("hyprlock: blur is 8 x 3 passes", re.search(r"(?m)^\s*blur_size\s*=\s*8\s*$", hyprlock) is not None
          and re.search(r"(?m)^\s*blur_passes\s*=\s*3\s*$", hyprlock) is not None)
    check("hyprlock: vibrancy is neutral", re.search(r"(?m)^\s*vibrancy\s*=\s*0\.0\s*$", hyprlock) is not None)
    check("hyprlock: input field uses the control radius (8 px)",
          re.search(r"(?m)^\s*rounding\s*=\s*8\s*$", hyprlock) is not None)
    core_lib = (SHARE / "tools" / "angel-core-lib.sh").read_text(encoding="utf-8")
    check("hyprlock: generator reads values from angel_glass.py",
          "glass_shell_values" in core_lib and "GLASS_BLUR_SIZE" in core_lib
          and "GLASS_BLUR_PASSES" in core_lib and "GLASS_LOCK_ROUNDING" in core_lib
          and "blur_size = ${blur_size:-8}" in core_lib and "blur_passes = ${blur_passes:-3}" in core_lib
          and "rounding = ${rounding:-8}" in core_lib and "vibrancy = ${vibrancy:-0.0}" in core_lib)
    check("kitty/hypr: angel color apply writes glass.lua and angel-glass.conf",
          "write_glass_configs" in core_lib and "--write lua" in core_lib and "--write kitty" in core_lib
          and re.search(r"sync_color_outputs\(\)\s*\{\s*write_glass_configs", core_lib) is not None)
    shell_block = core_lib.split("glass_shell_values() {", 1)[1].split("EOF\n}", 1)[0]
    fallback = dict(re.findall(r"(GLASS_[A-Z_]+)=([^\n]+)", shell_block))
    check("shell: fallback glass values match angel_glass.py --shell",
          fallback == glass.shell_values(), f"{fallback} != {glass.shell_values()}")
    check("kitty: generated kitty snippet writes the default opacity from the scale",
          "GLASS_KITTY_OPACITY" in core_lib and "angel-opacity.conf" in core_lib)

    # --- yazi ---------------------------------------------------------------
    yazi = (SKEL / "yazi" / "theme.toml").read_text(encoding="utf-8")
    mono_roles = {"#000000", "#333333", "#8C8C8C", "#D8D8D8", "#F2F2F2", "#FFFFFF"}
    yazi_colors = {value.upper() for value in re.findall(r"#[0-9A-Fa-f]{6}", yazi)}
    check("yazi: every color is a Mono role (black/gray/white only)",
          yazi_colors and yazi_colors <= mono_roles, str(sorted(yazi_colors - mono_roles)))

    print(f"\n{total} checks, {failures} failures")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
