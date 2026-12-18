// AngelOS! Firefox Glass - profile prefs.
// Delete this profile (or set angelos.firefox.glass to false) for stock Firefox.

// Load chrome/userChrome.css.
user_pref("toolkit.legacyUserProfileCustomizations.stylesheets", true);

// Transparent chrome only. Pages and video keep their own opaque surface.
user_pref("widget.transparent-windows", true);
user_pref("browser.tabs.allow_transparent_browser", false);

// Dark monochrome browser chrome, websites keep the light colour scheme.
user_pref("extensions.activeThemeID", "firefox-compact-dark@mozilla.org");
user_pref("browser.theme.toolbar-theme", 0);
user_pref("ui.systemUsesDarkTheme", 1);
user_pref("layout.css.prefers-color-scheme.content-override", 1);

// true: frosted glass surfaces (Hyprland blurs behind them).
// false: opaque monochrome fallback.
user_pref("angelos.firefox.glass", true);
