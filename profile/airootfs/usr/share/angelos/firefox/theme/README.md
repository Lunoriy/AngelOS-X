# AngelOS Glass – Firefox theme

Small, removable profile theme for the upstream Arch `firefox` package.

- `chrome/userChrome.css`: transparent tabs, toolbar and sidebar; content and
  fullscreen stay opaque.
- `user.js`: enables `userChrome.css` and sets a dark monochrome scheme.
- Hyprland blur: `conf/rules.lua` (`angelos-firefox-glass`), with no window
  opacity rule for Firefox.

Mozilla does not officially support `userChrome.css`; a Firefox update can
break the look, and Firefox then still starts with its standard UI.

```bash
angel-firefox-theme status
angel-firefox-theme install        # copy theme into ~/.mozilla/firefox/angelos-glass
angel-firefox-theme remove         # delete copied theme files; Firefox looks normal
```

The default profile is stable Firefox from Arch `extra`. A nightly test
profile is only a separate profile, never the default.
