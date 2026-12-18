# AngelOS Firefox Glass

Small profile theme for the stock Arch `firefox` package. Tabs, toolbar and
sidebar are frosted, monochrome and transparent to the wallpaper (blurred by
Hyprland). Websites and fullscreen video stay opaque.

## Files

- `chrome/userChrome.css` - monochrome surfaces and the glass layer.
- `user.js` - enables userChrome, dark chrome and the glass switch.
- `../profiles.ini` - makes `angelos.default` the default profile.

## Remove

Delete `~/.mozilla/firefox/angelos.default` and the `Profile0` entry in
`~/.mozilla/firefox/profiles.ini`. Firefox starts with its standard look.
If the profile only holds this theme, removing the whole `~/.mozilla/firefox`
directory is also fine.

## Opaque fallback

If the compositor does not expose alpha to Firefox, set
`angelos.firefox.glass` to `false` in `user.js` (or `about:config`). The
opaque monochrome theme stays; only transparency and blur are gone.

## License

Selector structure adapted from
[blurredfox](https://github.com/eromatiya/blurredfox) (MIT, Copyright (c) 2020
Gerome Matilla).
