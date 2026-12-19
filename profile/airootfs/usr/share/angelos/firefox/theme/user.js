// AngelOS Glass – Firefox profile prefs.
// This file is copied into the Firefox profile by `angel-firefox-theme install`.
// Remove it (or run `angel-firefox-theme remove`) to return to standard Firefox.

// Enable userChrome.css (unsupported by Mozilla, an update can disable it).
user_pref("toolkit.legacyUserProfileCustomizations.stylesheets", true);

// Dark monochrome scheme for the browser chrome.
user_pref("layout.css.prefers-color-scheme.content-override", 0);
user_pref("ui.systemUsesDarkTheme", 1);
user_pref("browser.theme.content-theme", 0);
user_pref("browser.theme.toolbar-theme", 0);
user_pref("devtools.theme", "dark");

// Keep Firefox's own tab strip so the transparent tabs are visible.
user_pref("browser.tabs.inTitlebar", 0);
