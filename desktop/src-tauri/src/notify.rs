//! System notifications for the person (frontend: services/systemNotifications.ts).
//!
//! tauri-plugin-notification shows them, but on the desktop it answers "granted" whatever
//! the system says, and it drops the click. So this module
//! - reads the real permission: `notification_permission`;
//! - shows one and brings the main window forward on a click: `notification_show`. macOS does
//!   that by itself for the app that posted it, so there the plugin shows it. On Windows and
//!   Linux the click reaches only the process that listens, so the plugin's own backends are
//!   called here with a listener.
//!
//! The click says nothing about which chat to open, and none is opened.

use tauri::AppHandle;

/// `granted`, `denied`, `prompt` (the system has not asked yet) or `unknown` (it does not say).
#[tauri::command]
pub async fn notification_permission(app: AppHandle) -> &'static str {
    tauri::async_runtime::spawn_blocking(move || permission(&app))
        .await
        .unwrap_or("unknown")
}

/// Show one notification of plain text. The system asks for its permission the first time.
#[tauri::command]
pub async fn notification_show(app: AppHandle, title: String, body: String) -> Result<(), String> {
    show(app, title, body)
}

#[cfg(target_os = "macos")]
fn permission(_app: &AppHandle) -> &'static str {
    use objc2_user_notifications::{
        UNAuthorizationStatus, UNNotificationSettings, UNUserNotificationCenter,
    };
    // The center raises an exception for a process outside an app bundle (`tauri dev`).
    let bundled = std::env::current_exe()
        .is_ok_and(|exe| exe.to_string_lossy().contains(".app/Contents/MacOS/"));
    if !bundled {
        return "unknown";
    }
    let (tx, rx) = std::sync::mpsc::channel();
    let answer = block2::RcBlock::new(move |s: std::ptr::NonNull<UNNotificationSettings>| {
        // SAFETY: the system passes a valid object for the time of the call.
        let _ = tx.send(unsafe { s.as_ref() }.authorizationStatus());
    });
    UNUserNotificationCenter::currentNotificationCenter()
        .getNotificationSettingsWithCompletionHandler(&answer);
    match rx.recv_timeout(std::time::Duration::from_secs(2)) {
        Ok(UNAuthorizationStatus::Denied) => "denied",
        Ok(UNAuthorizationStatus::NotDetermined) => "prompt",
        Ok(_) => "granted",
        Err(_) => "unknown",
    }
}

#[cfg(windows)]
fn permission(app: &AppHandle) -> &'static str {
    use windows::UI::Notifications::{NotificationSetting, ToastNotificationManager};
    let Some(id) = installed_app_id(app) else {
        return "unknown";
    };
    match ToastNotificationManager::CreateToastNotifierWithId(&id.into()).and_then(|n| n.Setting()) {
        Ok(NotificationSetting::Enabled) => "granted",
        Ok(
            NotificationSetting::DisabledForApplication
            | NotificationSetting::DisabledForUser
            | NotificationSetting::DisabledByGroupPolicy,
        ) => "denied",
        _ => "unknown",
    }
}

/// A Linux desktop has no permission to read.
#[cfg(not(any(windows, target_os = "macos")))]
fn permission(_app: &AppHandle) -> &'static str {
    "unknown"
}

/// The id the installer registered for the app; None for a build run from `target`, which
/// has none (the plugin tells them apart the same way).
#[cfg(windows)]
fn installed_app_id(app: &AppHandle) -> Option<String> {
    let exe = std::env::current_exe().ok()?;
    let dir = exe.parent()?;
    let from_target = dir.ends_with("target\\debug") || dir.ends_with("target\\release");
    (!from_target).then(|| app.config().identifier.clone())
}

#[cfg(windows)]
fn show(app: AppHandle, title: String, body: String) -> Result<(), String> {
    use tauri_winrt_notification::Toast;
    let id = installed_app_id(&app).unwrap_or_else(|| Toast::POWERSHELL_APP_ID.to_string());
    Toast::new(&id)
        .title(&title)
        .text1(&body)
        .sound(None)
        .on_activated(move |_| {
            crate::focus_main_window(&app);
            Ok(())
        })
        .show()
        .map_err(|e| e.to_string())
}

#[cfg(target_os = "linux")]
fn show(app: AppHandle, title: String, body: String) -> Result<(), String> {
    use std::sync::atomic::{AtomicUsize, Ordering};
    /// Notifications whose click is waited for, one thread each: a desktop may keep one until
    /// it is dismissed. Past the limit a notification is shown and its click does nothing.
    const MAX_WAITING: usize = 16;
    static WAITING: AtomicUsize = AtomicUsize::new(0);
    /// Leaves on every way out: a lost session bus panics in the listener.
    struct Listener;
    impl Drop for Listener {
        fn drop(&mut self) {
            WAITING.fetch_sub(1, Ordering::SeqCst);
        }
    }

    std::thread::Builder::new()
        .name("notification".into())
        .spawn(move || {
            // The body is markup where the desktop says so: a chat's words are not.
            let markup = notify_rust::get_capabilities()
                .map_or(true, |all| all.iter().any(|c| c == "body-markup"));
            let shown = notify_rust::Notification::new()
                .appname("SwarmAI")
                .summary(&title)
                .body(&if markup { escape_markup(&body) } else { body })
                .auto_icon()
                .action("default", "")
                .show();
            let handle = match shown {
                Ok(handle) => handle,
                Err(e) => return eprintln!("[Tauri] notification not shown: {}", e),
            };
            let before = WAITING.fetch_add(1, Ordering::SeqCst);
            let _listener = Listener;
            if before < MAX_WAITING {
                let _ = handle.wait_for_response(|r: &notify_rust::NotificationResponse| {
                    if r.is_default_action() {
                        crate::focus_main_window(&app);
                    }
                });
            }
        })
        .map(|_| ())
        .map_err(|e| e.to_string())
}

#[cfg(not(any(windows, target_os = "linux")))]
fn show(app: AppHandle, title: String, body: String) -> Result<(), String> {
    use tauri_plugin_notification::NotificationExt;
    app.notification()
        .builder()
        .title(title)
        .body(body)
        .show()
        .map_err(|e| e.to_string())
}

#[cfg(any(target_os = "linux", test))]
fn escape_markup(text: &str) -> String {
    text.replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
}

#[cfg(test)]
mod tests {
    use super::escape_markup;

    #[test]
    fn a_chats_words_are_no_markup() {
        assert_eq!(
            escape_markup("a <b>&</b> &lt;"),
            "a &lt;b&gt;&amp;&lt;/b&gt; &amp;lt;"
        );
    }
}
