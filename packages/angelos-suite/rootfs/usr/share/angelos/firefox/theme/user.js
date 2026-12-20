// AngelOS Glass - Firefox profile prefs.
// Managed by `angel firefox glass on|off|status`.
// `off` removes this file, so Firefox returns to its standard UI.
//
// This file only prepares the transparent chrome. Pages are not restyled.

// Enable chrome/userChrome.css (unsupported by Mozilla; an update can change
// selectors, but Firefox then starts with its normal, opaque UI).
user_pref("toolkit.legacyUserProfileCustomizations.stylesheets", true);

// Let the window surface carry alpha so the glass chrome can show the
// desktop through Hyprland blur. The CSS keeps the page area opaque.
user_pref("browser.tabs.allow_transparent_browser", true);
user_pref("widget.transparent-windows", true);

// Keep Firefox's own tab strip visible above the toolbar.
user_pref("browser.tabs.inTitlebar", 0);

// Dark browser chrome without forcing a color scheme on websites.
user_pref("browser.theme.toolbar-theme", 0);
