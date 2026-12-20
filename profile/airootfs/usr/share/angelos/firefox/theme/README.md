# AngelOS Glass - Firefox profile theme

Small, removable monochrome profile theme for the upstream Arch `firefox`
package. No fork, no Nightly.

- `chrome/userChrome.css`: dark glass tint on tabs, toolbar and sidebar only;
  rounded tabs and fields; page content and fullscreen video stay opaque.
- `user.js`: enables `userChrome.css`, transparency and the tab strip. Pages
  are not restyled; there is no `userContent.css`.
- `policies.json`: suppresses onboarding and "More from Mozilla"; installed
  system-wide as `/usr/lib/firefox/distribution/policies.json`.
- Hyprland: `angelos-firefox-glass` (blur, rounding, opacity 1.0) and
  `angelos-firefox-fullscreen` (opaque, no blur or rounding) in
  `etc/skel/.config/hypr/conf/rules.lua`.

Mozilla does not officially support `userChrome.css`. If an update changes
selectors or the compositor cannot show alpha, the dark glass tint remains a
readable opaque-looking fallback.

```bash
angel firefox glass on       # default after install; write profile files + profiles.ini
angel firefox glass status   # show on/off for the AngelOS Glass profile
angel firefox glass off      # remove theme files, keep Firefox profile data
```

`angel-firefox-theme install|remove|status` remains an alias. Exit codes:
0 ok, 1 error, 2 usage. `--user <name>` targets another user's home.
