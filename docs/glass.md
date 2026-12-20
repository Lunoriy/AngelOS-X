# AngelOS!X glass

The GTK themes import [angel_glass.py](../profile/airootfs/usr/share/angelos/angel_glass.py).
It uses the desktop roles from [angel_colors.py](../profile/airootfs/usr/share/angelos/shell/angel_colors.py).
Both players share [player_glass.py](../profile/airootfs/usr/share/angelos/player_glass.py).
Hyprland, hyprlock, kitty and terminal utilities use native configuration files.
Check the static settings against the GTK scale with `python3 -B tools/test-glass.py`
when changing the defaults. User opacity and player overrides take precedence.

## Baseline audit at 8fb774a

Alpha values describe background opacity. Sizes are logical pixels unless
marked as points, terminal cells or native settings. Hyprland supplies window
blur and shadows. Layer surfaces use their own CSS shadows.

| Surface | Original glass, geometry and type | Inconsistency |
| --- | --- | --- |
| Top bar | Alpha .60, 30 high, radius 15, margin 6, reserved height 42. Line 1 at .16, shadow 0/4/18 at .45. Buttons 2×8, radius 10. Text 13, date 11. | Date used dim directly over the lightest glass. |
| Control center and calendar | Alpha .80, radius 18, padding 14, line 1 at .26, shadow 0/10/32 at .45. Tiles .07/.14/.26, radius 12. Notifications radius 10, padding 8×10, text 11–14. | Urgency could be lost on replacement or overridden by the app label style. No desktop level indicator. |
| Launcher | Alpha .62, search and preview .72. Radius 22/14/12/16, padding 18, line 1 at .26, shadow 0/14/40 at .45. Text 11/12/13/16. | Command rows overrode selection. The panel was lighter than the control center. |
| Angel Player and AngelOS VLC | Window .802, panel .72, header .60, toast .92. Radius 16/12, line 1 at .16, panel padding 8×14, margins 12. Labels 10.5 pt, primary 12 pt, VLC title and glyph 16/34 pt. Reveal 160–200 ms. | Dawn used violet #1A1326 and coral #FF9E7A. Mono used #F0F0F0 and #9E9E9E. VLC added controller opacity .96/.94 and video .88/.84, both 1 in fullscreen. |
| Hyprland | Radius 8 globally, 12 on kitty, Files, Firefox and VLC. Gaps 10/18, border 2, active gradient at 45°, inactive dim AA. Shadow range 14, power 3, black 88. Blur 8 × 3, vibrancy .20, layer cutoff .08. Group titles 10. | Terminal forced tiled. Other desktop apps faded to .92/.88. Window entry used 92% scale and speed 4.6. |
| kitty, Mai and Files | Opacity .82, padding 16 pt, type 12 pt at 110% line height. Blur 24 is the macOS/KDE fallback. Mai prints in the terminal. Yazi has transparent app/status, inverse selection, #2A2A2A mode backgrounds, #5A5A5A separators and #9E9E9E secondary text. | Several grays were outside the Mono roles. These tools inherit the terminal font, frame, blur and shadow. |
| fastfetch and btop | No own background. fastfetch logo padding 1/2/4 cells (top/left/right), key width 12, Dawn sky/fg or Mono halo/fg. btop rounded cells, empty main_bg, theme_background false. | Decorative ramps and btop selection/graphs used extra colors. Installed presets and skel must agree. |
| hyprlock | Screenshot, 2 passes, size implicit, brightness .8172, vibrancy .1696. Field 20% × 5%, radius 8, outline 2, black CC, clock 72 at y=80. | Static #F0F0F0 and generated mode colors differed. A bright screenshot could hide the clock. |
| Firefox | Chrome .68/.78, hover .08, selection .14, line .18, radii 8/10/12. Window opacity 1, fullscreen radius 0. | Chrome had separate near-black tones. The opaque #0C0C0C page backstop is intentional. |

## Roles and scale

| Role | Dawn | Mono |
| --- | --- | --- |
| Background / track | #10131A / #2A3040 | #000000 / #333333 |
| Foreground / dim | #E6EAF2 / #8A93A8 | #F2F2F2 / #8C8C8C |
| Sky / halo | #8EC5FF / #FFF1CC | #D8D8D8 / #FFFFFF |
| Success / warning / error | #8FE3B0 / #FFD28A / #FF8FA3 | #FFFFFF / #C4C4C4 / #FFFFFF |

- Use 4/8/12/16 for spacing, 8 for controls, 12 for windows and tiles,
  22 for large panels, half-height for pills. The bar keeps its 30/6/42 geometry.
  GTK labels use 12/13/14/16 px. kitty uses 12 pt type and 12 pt padding
  (16 px at 96 DPI). Fontconfig requests grayscale antialiasing and slight hinting.
- Base surfaces use .82 and overlays .92. The bar and launcher retain their
  underlying .60/.62 tint. The second layer starts at
  `(.82 - base) / (1 - base)` and adds .10 down the panel. Composed opacity
  runs from .82 to about .86. Nested cards use foreground at .06,
  hover .08 and selected accent .12. Secondary labels use foreground at .86.
  Focus outlines are 2 px. Lines use .16 or .26. Large panels use a
  0/8/24 black shadow at .40. The compact bar uses 0/4/12.
- Window gaps are 8/16 with a 2 px border, 24 shadow range at .40 and
  neutral blur 8 × 3. Lock screenshots use the same blur and brightness .36.
  GTK feedback takes 120 ms and player reveals 160 ms. Window entry starts
  at 97% and lasts 200 ms. Exit, fading and borders take 160 ms.
- kitty starts centered at 80% × 70%. At 1920 × 1080 that leaves nominal
  side margins of 192 px and vertical margins of 162 px before reserved areas.
  Physical centimeters depend on the panel and scaling. Use Super + drag
  to move and Super + V to tile. Files stays tiled.
- The bottom OSD shows volume or brightness for 1.2 s after the latest change.
  Device commands run independently of the bar. Critical notifications have
  an extra edge and a bold app label, including in Mono.

## Verification on hardware

The offline contrast test uses flat black and white sRGB backdrops and
alpha compositing. It requires at least 4.5 to 1 for the sampled default
text and states. Custom palettes and user opacity overrides are outside that
guarantee. Check fractional scaling, glyph fallback, frame pacing, window
class matching, keyboard focus and OSD input pass-through in a live session.
Check both color modes after switching and unlocking. Inspect the Firefox
sidebar against a white page and toggle fullscreen during active playback
in both players. Verify the corners, subtitles and black bars on real video.
