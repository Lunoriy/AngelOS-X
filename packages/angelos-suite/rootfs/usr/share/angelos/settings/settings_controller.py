"""Dialog-driven actions for AngelOS! Settings.

The controller asks the prompter (the terminal dialogs) for a value and a
confirmation before every change. A cancel at any dialog returns without
writing anything. Errors become one English line in a dialog.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

from settings_core import (
    BAR_DATE_VALUES,
    BAR_TIME_VALUES,
    GLASS_MAX,
    GLASS_MIN,
    IDLE_MAX_MINUTES,
    LID_MODE_LABELS,
    LID_MODES,
    POWER_PROFILE_LABELS,
    POWER_PROFILES,
    ROLE_LABELS,
    ROLES,
    SettingsError,
    SystemState,
    username_error,
)

DATE_LABELS = {
    "short": "Short (Sat, 19 Dec)",
    "long": "Long (Saturday, 19 December 2026)",
    "iso": "ISO (2026-12-19)",
}
TIME_LABELS = {"24h": "24-hour (23:45)", "12h": "12-hour (11:45 PM)"}
MODE_LABELS = ["Dawn (color)", "Mono (black/gray/white)"]
MODE_VALUES = ["color", "mono"]


class SettingsController:
    def __init__(self, state: SystemState, ui, privileged_runner=None, user_runner=None):
        self.state = state
        self.ui = ui
        self._privileged_runner = privileged_runner
        self._user_runner = user_runner

    # -- helpers ------------------------------------------------------------
    def _guard(self, func, *args) -> bool:
        try:
            return bool(func(*args))
        except SettingsError as exc:
            self.ui.message("Error", str(exc), "error")
            return False
        except Exception as exc:  # never show a traceback
            self.ui.message("Error", f"Unexpected error: {exc}", "error")
            return False

    def _system_apply(self, kind: str, value: str) -> str:
        if self._privileged_runner is not None:
            return self._privileged_runner(kind, value)
        if self.state.root is not None:
            return self.state.apply_system(kind, value)
        core = Path(__file__).with_name("settings_core.py")
        rc, out, err = self.state.run_cmd(
            ["pkexec", sys.executable, str(core), "apply", kind, value], timeout=60.0,
        )
        if rc != 0:
            line = ""
            for candidate in (err or "").splitlines():
                if candidate.strip():
                    line = candidate.strip()
                    break
            if not line and out.strip():
                line = out.strip().splitlines()[-1].strip()
            raise SettingsError(line or f"Could not change {kind}.")
        return value

    def _confirm(self, question: str) -> bool:
        return bool(self.ui.confirm(question))

    # -- language and keyboard ---------------------------------------------
    def edit_locale(self) -> bool:
        return self._guard(self._edit_locale)

    def _edit_locale(self) -> bool:
        options = self.state.available_locales()
        if not options:
            raise SettingsError("No locales found in /etc/locale.gen.")
        current = self.state.locale()
        index = self.ui.choose(
            "System language", options, options.index(current) if current in options else 0
        )
        if index is None or not 0 <= index < len(options):
            return False
        value = options[index]
        if value == current:
            self.ui.message("System language", f"Already set to {value}.", "info", wait=False)
            return False
        if not self._confirm(
            f"Set the system language to {value}?\nThis updates /etc/locale.gen and /etc/locale.conf."
        ):
            return False
        self._system_apply("locale", value)
        self.ui.message("System language", f"System language set to {value}.", "ok", wait=False)
        return True

    def edit_console_keymap(self) -> bool:
        return self._guard(self._edit_console_keymap)

    def _edit_console_keymap(self) -> bool:
        value = self.ui.prompt(
            "Console keymap", initial=self.state.console_keymap(), hint="e.g. de-latin1 or us"
        )
        if value is None:
            return False
        value = value.strip()
        if not value:
            raise SettingsError("Console keymap cannot be empty.")
        if not self._confirm(
            f"Set the console keyboard layout to {value}?\nThis updates /etc/vconsole.conf."
        ):
            return False
        self._system_apply("keymap", value)
        self.ui.message("Console keymap", f"Console keyboard layout set to {value}.", "ok", wait=False)
        return True

    def edit_hypr_layout(self) -> bool:
        return self._guard(self._edit_hypr_layout)

    def _edit_hypr_layout(self) -> bool:
        value = self.ui.prompt(
            "Hyprland keyboard layout", initial=self.state.hypr_layout(), hint="e.g. de or us,de"
        )
        if value is None:
            return False
        value = value.strip()
        if not value:
            raise SettingsError("Hyprland keyboard layout cannot be empty.")
        if not self._confirm(
            f"Set the Hyprland keyboard layout to {value}?\nThis updates the session input config."
        ):
            return False
        self.state.apply_hypr_layout(value)
        self.ui.message(
            "Hyprland keyboard layout", f"Hyprland keyboard layout set to {value}.", "ok", wait=False
        )
        return True

    def edit_timezone(self) -> bool:
        return self._guard(self._edit_timezone)

    def _edit_timezone(self) -> bool:
        options = self.state.available_timezones()
        current = self.state.timezone()
        if not options:
            raise SettingsError("No time zones found under /usr/share/zoneinfo.")
        index = self.ui.choose(
            "Time zone", options, options.index(current) if current in options else 0
        )
        if index is None or not 0 <= index < len(options):
            return False
        value = options[index]
        if value == current:
            self.ui.message("Time zone", f"Already set to {value}.", "info", wait=False)
            return False
        if not self._confirm(
            f"Set the time zone to {value}?\nThis updates /etc/localtime."
        ):
            return False
        self._system_apply("timezone", value)
        self.ui.message("Time zone", f"Time zone set to {value}.", "ok", wait=False)
        return True

    # -- clock and top bar --------------------------------------------------
    def toggle_ntp(self) -> bool:
        return self._guard(self._toggle_ntp)

    def _toggle_ntp(self) -> bool:
        current = self.state.ntp_enabled()
        target = True if current is None else not current
        word = "on" if target else "off"
        if not self._confirm(f"Turn NTP time synchronization {word}?"):
            return False
        self._system_apply("ntp", word)
        self.ui.message("NTP time sync", f"NTP time synchronization is {word}.", "ok", wait=False)
        return True

    def edit_time_format(self) -> bool:
        return self._guard(self._edit_time_format)

    def _edit_time_format(self) -> bool:
        current = self.state.bar_clock()[0]
        labels = [TIME_LABELS[value] for value in BAR_TIME_VALUES]
        index = self.ui.choose(
            "Top bar clock", labels,
            BAR_TIME_VALUES.index(current) if current in BAR_TIME_VALUES else 0,
        )
        if index is None or not 0 <= index < len(BAR_TIME_VALUES):
            return False
        value = BAR_TIME_VALUES[index]
        if value == current:
            self.ui.message("Top bar clock", f"Already set to {value}.", "info", wait=False)
            return False
        if not self._confirm(f"Use the {labels[index]} format in the top bar?"):
            return False
        self.state.apply_bar_clock(time_format=value)
        self.ui.message("Top bar clock", f"Top bar clock format: {value}.", "ok", wait=False)
        return True

    def edit_date_format(self) -> bool:
        return self._guard(self._edit_date_format)

    def _edit_date_format(self) -> bool:
        current = self.state.bar_clock()[1]
        labels = [DATE_LABELS[value] for value in BAR_DATE_VALUES]
        index = self.ui.choose(
            "Top bar date", labels,
            BAR_DATE_VALUES.index(current) if current in BAR_DATE_VALUES else 0,
        )
        if index is None or not 0 <= index < len(BAR_DATE_VALUES):
            return False
        value = BAR_DATE_VALUES[index]
        if value == current:
            self.ui.message("Top bar date", f"Already set to {value}.", "info", wait=False)
            return False
        if not self._confirm(f"Use the {labels[index]} format in the top bar?"):
            return False
        self.state.apply_bar_clock(date_format=value)
        self.ui.message("Top bar date", f"Top bar date format: {value}.", "ok", wait=False)
        return True

    # -- hostname -----------------------------------------------------------
    def edit_hostname(self) -> bool:
        return self._guard(self._edit_hostname)

    def _edit_hostname(self) -> bool:
        value = self.ui.prompt("Hostname", initial=self.state.hostname(), hint="e.g. angelos")
        if value is None:
            return False
        value = value.strip()
        if not value:
            raise SettingsError("Hostname cannot be empty.")
        if not self._confirm(
            f"Set the hostname to {value}?\nThis updates /etc/hostname and /etc/hosts together."
        ):
            return False
        self._system_apply("hostname", value)
        self.ui.message("Hostname", f"Hostname set to {value}.", "ok", wait=False)
        return True

    # -- default applications ----------------------------------------------
    def edit_default_app(self, role: str) -> bool:
        return self._guard(self._edit_default_app, role)

    def _edit_default_app(self, role: str) -> bool:
        if role not in ROLES:
            raise SettingsError(f"Unknown app role: {role}.")
        entries = self.state.entries_for_role(role)
        if not entries:
            raise SettingsError(f"No installed {ROLE_LABELS[role].lower()} found in .desktop files.")
        labels = [f"{entry['name']} ({entry['id']})" for entry in entries]
        current = self.state.default_app(role)
        current_index = 0
        for position, entry in enumerate(entries):
            if entry["id"] == current:
                current_index = position
                break
        index = self.ui.choose(f"Default {ROLE_LABELS[role].lower()}", labels, current_index)
        if index is None or not 0 <= index < len(entries):
            return False
        entry = entries[index]
        if entry["id"] == current:
            self.ui.message(ROLE_LABELS[role], f"Already set to {entry['name']}.", "info", wait=False)
            return False
        if not self._confirm(f"Set the default {ROLE_LABELS[role].lower()} to {entry['name']}?"):
            return False
        self.state.apply_default_app(role, entry["id"])
        self.ui.message(
            ROLE_LABELS[role], f"Default {ROLE_LABELS[role].lower()} set to {entry['name']}.", "ok",
            wait=False,
        )
        return True

    # -- appearance ---------------------------------------------------------
    def edit_color_mode(self) -> bool:
        return self._guard(self._edit_color_mode)

    def _edit_color_mode(self) -> bool:
        current = self.state.color_mode()
        index = self.ui.choose(
            "Appearance", MODE_LABELS, MODE_VALUES.index(current) if current in MODE_VALUES else 0
        )
        if index is None or not 0 <= index < len(MODE_VALUES):
            return False
        value = MODE_VALUES[index]
        if value == current:
            self.ui.message("Appearance", f"Already set to {MODE_LABELS[index]}.", "info", wait=False)
            return False
        if not self._confirm(f"Switch the appearance to {MODE_LABELS[index]}?"):
            return False
        self.state.apply_color_mode(value)
        self.ui.message("Appearance", f"Appearance set to {MODE_LABELS[index]}.", "ok", wait=False)
        return True

    def edit_glass(self) -> bool:
        return self._guard(self._edit_glass)

    def _edit_glass(self) -> bool:
        value = self.ui.prompt(
            "Glass strength", initial=f"{self.state.glass_alpha():.2f}",
            hint=f"{GLASS_MIN:.2f} (more transparent) to {GLASS_MAX:.2f} (more opaque)",
        )
        if value is None:
            return False
        value = value.strip()
        if not value:
            raise SettingsError("Glass strength cannot be empty.")
        try:
            number = float(value)
        except ValueError:
            raise SettingsError(
                f"Glass strength must be a number between {GLASS_MIN:.2f} and {GLASS_MAX:.2f}."
            )
        if not GLASS_MIN <= number <= GLASS_MAX:
            raise SettingsError(
                f"Glass strength must be between {GLASS_MIN:.2f} and {GLASS_MAX:.2f}."
            )
        if not self._confirm(f"Set the glass strength to {number:.2f}?"):
            return False
        text = self.state.apply_glass_alpha(number)
        self.ui.message("Glass strength", f"Glass strength set to {text}.", "ok", wait=False)
        return True

    # -- energy --------------------------------------------------------------
    def edit_power_profile(self) -> bool:
        return self._guard(self._edit_power_profile)

    def _edit_power_profile(self) -> bool:
        overview = self.state.power_overview()
        if not overview.profile_available:
            raise SettingsError(
                "Power profile is unavailable: power-profiles-daemon is not running."
            )
        current = overview.profile
        labels = [POWER_PROFILE_LABELS[value] for value in POWER_PROFILES]
        index = self.ui.choose(
            "Power profile", labels,
            POWER_PROFILES.index(current) if current in POWER_PROFILES else 1,
        )
        if index is None or not 0 <= index < len(POWER_PROFILES):
            return False
        value = POWER_PROFILES[index]
        if value == current:
            self.ui.message("Power profile", f"Already set to {labels[index]}.", "info", wait=False)
            return False
        if not self._confirm(f"Switch the power profile to {labels[index]}?"):
            return False
        self.state.apply_power_profile(value)
        self.ui.message("Power profile", f"Power profile set to {labels[index]}.", "ok", wait=False)
        return True

    def edit_lid_mode(self) -> bool:
        return self._guard(self._edit_lid_mode)

    def _edit_lid_mode(self) -> bool:
        overview = self.state.power_overview()
        current = overview.lid_mode
        labels = [LID_MODE_LABELS[value] for value in LID_MODES]
        index = self.ui.choose(
            "Lid close action", labels,
            LID_MODES.index(current) if current in LID_MODES else 1,
        )
        if index is None or not 0 <= index < len(LID_MODES):
            return False
        value = LID_MODES[index]
        if value == current:
            self.ui.message("Lid close action", f"Already set to {labels[index]}.",
                            "info", wait=False)
            return False
        if not self._confirm(
            f"Set the lid close action to {labels[index]}?\n"
            "This updates /etc/systemd/logind.conf.d/angelos-power.conf."
        ):
            return False
        self._system_apply("power_lid", value)
        self.ui.message("Lid close action", f"Lid close action set to {labels[index]}.",
                        "ok", wait=False)
        return True

    def edit_idle_time(self) -> bool:
        return self._guard(self._edit_idle_time)

    def _edit_idle_time(self) -> bool:
        overview = self.state.power_overview()
        initial = "off" if overview.idle_minutes <= 0 else str(overview.idle_minutes)
        value = self.ui.prompt(
            f"Idle suspend in minutes (1-{IDLE_MAX_MINUTES}, or off)",
            initial=initial, hint="e.g. 15",
        )
        if value is None:
            return False
        text = value.strip().lower()
        if text in ("off", "0"):
            target = "off"
            label = "off"
        elif re.fullmatch(r"[0-9]+", text) and 1 <= int(text) <= IDLE_MAX_MINUTES:
            target = str(int(text))
            label = f"{target} min"
        else:
            raise SettingsError(f"Idle suspend must be 1-{IDLE_MAX_MINUTES} minutes or off.")
        if target == initial:
            self.ui.message("Idle suspend", f"Already set to {label}.", "info", wait=False)
            return False
        question = (f"Lock and suspend after {label} without input?"
                    if target != "off" else "Turn idle suspend off?")
        if not self._confirm(question):
            return False
        self.state.apply_idle_minutes(target)
        self.ui.message("Idle suspend", f"Idle suspend set to {label}.", "ok", wait=False)
        return True

    # -- users ---------------------------------------------------------------
    def _user_tool(self) -> Path:
        override = os.environ.get("ANGELOS_USER_TOOL", "").strip()
        if override:
            return Path(override)
        return Path(__file__).resolve().parent.parent / "tools" / "angel-user.py"

    def _user_apply(self, action: list[str], input_text: str | None = None) -> str:
        """Run an account change; production writes always use pkexec."""
        tool = self._user_tool()
        command = ["pkexec", str(tool), *action]
        if self._user_runner is not None:
            rc, out, err = self._user_runner(command, input_text)
        elif self.state.root is not None:
            env = dict(self.state.env)
            env.update({
                "ANGEL_USER_ROOT": str(self.state.root),
                "ANGEL_USER_ALLOW_NONROOT": "1",
                "LC_ALL": "C",
            })
            try:
                proc = subprocess.run(
                    [sys.executable, str(tool), *action], input=input_text,
                    capture_output=True, text=True, timeout=60.0, env=env,
                )
            except FileNotFoundError:
                raise SettingsError("The angel user tool is missing.")
            except subprocess.TimeoutExpired:
                raise SettingsError("The account action timed out.")
            rc, out, err = proc.returncode, proc.stdout, proc.stderr
        else:
            rc, out, err = self.state.run_cmd(command, timeout=120.0, input_text=input_text)
        if rc != 0:
            line = ""
            for candidate in (err or "").splitlines():
                if candidate.strip():
                    line = candidate.strip()
                    break
            if not line and out.strip():
                line = out.strip().splitlines()[-1].strip()
            raise SettingsError(line or f"Could not run account action: {action[0]}.")
        return " ".join(action)

    def _prompt_new_password(self, name: str) -> str | None:
        first = self.ui.prompt(
            f"New password for {name}", secret=True,
            hint="The password is never shown or logged.",
        )
        if first is None:
            return None
        if not first:
            raise SettingsError("Password must not be empty.")
        second = self.ui.prompt("Repeat password", secret=True)
        if second is None:
            return None
        if first != second:
            raise SettingsError("Passwords do not match.")
        return first

    def _account(self, name: str):
        account = self.state.users_section().account(name)
        if account is None:
            raise SettingsError(f"User not found: {name}")
        return account

    def manage_user(self, name: str) -> bool:
        return self._guard(self._manage_user, name)

    def _manage_user(self, name: str) -> bool:
        section = self.state.users_section()
        actions = section.actions_for(name)
        index = self.ui.choose(
            f"User {name}", [action.label for action in actions], 0,
            descriptions=[action.description for action in actions],
        )
        if index is None or not 0 <= index < len(actions):
            return False
        key = actions[index].key
        if key.startswith("user-passwd:"):
            return self._edit_user_password(name)
        if key.startswith(("user-lock:", "user-unlock:")):
            return self._toggle_user_lock(name)
        if key.startswith("user-groups:"):
            return self._show_user_groups(name)
        return False

    def add_user(self) -> bool:
        return self._guard(self._add_user)

    def _add_user(self) -> bool:
        name = self.ui.prompt("New user name", hint="lowercase letters, digits, _ or -")
        if name is None:
            return False
        name = name.strip()
        error = username_error(name)
        if error:
            raise SettingsError(error)
        if self.state.users_section().account(name) is not None:
            raise SettingsError(f"User already exists: {name}")
        password = self._prompt_new_password(name)
        if password is None:
            return False
        if not self._confirm(f"Create user {name} with a home directory and password?"):
            return False
        self._user_apply(["add", name], input_text=password + "\n")
        self.ui.message("Create user", f"Created user {name}.", "ok", wait=False)
        return True

    def edit_user_password(self, name: str) -> bool:
        return self._guard(self._edit_user_password, name)

    def _edit_user_password(self, name: str) -> bool:
        error = username_error(name)
        if error:
            raise SettingsError(error)
        account = self._account(name)
        if account.is_uid0:
            raise SettingsError(f"Refusing to change the password of UID 0 account: {name}")
        password = self._prompt_new_password(name)
        if password is None:
            return False
        if not self._confirm(f"Set a new password for {name}?"):
            return False
        self._user_apply(["passwd", name], input_text=password + "\n")
        self.ui.message("Change password", f"Password updated for {name}.", "ok", wait=False)
        return True

    def toggle_user_lock(self, name: str) -> bool:
        return self._guard(self._toggle_user_lock, name)

    def _toggle_user_lock(self, name: str) -> bool:
        error = username_error(name)
        if error:
            raise SettingsError(error)
        account = self._account(name)
        if account.is_uid0:
            raise SettingsError(f"Refusing to change UID 0 account: {name}")
        locking = not account.locked
        action = "lock" if locking else "unlock"
        word = "Lock" if locking else "Unlock"
        if not self._confirm(f"{word} the password of {name}?"):
            return False
        self._user_apply([action, name])
        self.ui.message(
            f"{word} account",
            f"{'Locked' if locking else 'Unlocked'} user {name}.",
            "ok", wait=False,
        )
        return True

    def show_user_groups(self, name: str) -> bool:
        return self._guard(self._show_user_groups, name)

    def _show_user_groups(self, name: str) -> bool:
        error = username_error(name)
        if error:
            raise SettingsError(error)
        account = self._account(name)
        groups = " ".join(account.groups) if account.groups else "-"
        self.ui.message("Groups", f"{name}: {groups}", "info", wait=False)
        return True
