//! The voice entry's two fixed rules, kept free of Tauri so they are tested on their own
//! (`rustc --edition 2021 --test src/voice_policy.rs`).
//!
//! - What the overlay window may invoke. The overlay is a second webview drawn over every app;
//!   app commands in Tauri 2 are not limited by capabilities unless the app declares an app
//!   manifest, so without this rule the overlay could call every command the main window can
//!   (the terminal, the backend's start/stop, screen capture). lib.rs's invoke handler asks
//!   `overlay_may_invoke` before any app command from the overlay runs.
//! - What a global shortcut must look like: at least one modifier and one key that is not a
//!   modifier, so a shortcut can never swallow a plain key (Space, A) in every app.

/// The overlay window's label (voice.rs OVERLAY_LABEL).
pub const OVERLAY_LABEL: &str = "voice-overlay";

/// The app commands the overlay calls: Stop (the same call as the stop shortcut) and hiding itself.
pub const OVERLAY_COMMANDS: &[&str] = &["computer_stop", "voice_overlay_hide"];

/// Whether an app command `command` invoked from the webview labelled `label` may run. Every
/// webview other than the overlay keeps what it had.
pub fn overlay_may_invoke(label: &str, command: &str) -> bool {
    label != OVERLAY_LABEL || OVERLAY_COMMANDS.contains(&command)
}

const MODIFIERS: &[&str] = &[
    "alt", "option", "shift", "ctrl", "control", "cmd", "command", "super", "meta",
    "commandorcontrol", "commandorctrl", "cmdorcontrol", "cmdorctrl",
];

fn is_modifier(part: &str) -> bool {
    MODIFIERS.contains(&part.to_ascii_lowercase().as_str())
}

/// Why `accelerator` may not be a global shortcut, or None when it may.
pub fn shortcut_refusal(accelerator: &str) -> Option<String> {
    let parts: Vec<&str> = accelerator.split('+').map(|p| p.trim()).collect();
    if parts.iter().any(|p| p.is_empty()) {
        return Some(format!("'{}' has an empty key", accelerator));
    }
    let (key, modifiers) = parts.split_last()?;
    if is_modifier(key) {
        return Some(format!("'{}' ends in a modifier; it needs a key after the modifiers", accelerator));
    }
    if modifiers.is_empty() {
        return Some(format!(
            "'{}' has no modifier: a global shortcut needs one (Alt, Shift, Ctrl, Cmd), or it would take the key from every app",
            accelerator
        ));
    }
    if let Some(bad) = modifiers.iter().find(|m| !is_modifier(m)) {
        return Some(format!("'{}': {} is not a modifier", accelerator, bad));
    }
    None
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_overlay_reaches_only_its_own_commands() {
        assert!(overlay_may_invoke(OVERLAY_LABEL, "computer_stop"));
        assert!(overlay_may_invoke(OVERLAY_LABEL, "voice_overlay_hide"));
        for cmd in ["pty_spawn", "pty_write", "start_backend", "stop_backend", "get_caller_key",
                    "screen_capture_current_display", "copy_to_clipboard", "copy_rich_to_clipboard", "save_copy", "voice_set_ptt_shortcut",
                    "voice_set_stop_shortcut", "voice_overlay_show", "take_deep_link"] {
            assert!(!overlay_may_invoke(OVERLAY_LABEL, cmd), "{} reached from the overlay", cmd);
        }
    }

    #[test]
    fn other_windows_keep_every_command() {
        assert!(overlay_may_invoke("main", "pty_spawn"));
        assert!(overlay_may_invoke("main", "computer_stop"));
    }

    #[test]
    fn a_shortcut_needs_a_modifier_and_a_key() {
        assert_eq!(shortcut_refusal("Alt+Shift+Space"), None);
        assert_eq!(shortcut_refusal("Alt+Shift+Escape"), None);
        assert_eq!(shortcut_refusal("CommandOrControl+Shift+K"), None);
        assert!(shortcut_refusal("Space").is_some());
        assert!(shortcut_refusal("A").is_some());
        assert!(shortcut_refusal("Alt+Shift").is_some());
        assert!(shortcut_refusal("Alt++Space").is_some());
        assert!(shortcut_refusal("Foo+Space").is_some());
    }
}
