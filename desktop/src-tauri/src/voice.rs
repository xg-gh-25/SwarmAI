//! Voice entry in the desktop shell (design docs/design/2026-12-18-computer-use.md §3.5).
//!
//! - A global push-to-talk shortcut (Tauri global-shortcut plugin), registered with the
//!   accelerator the main window passes from the person's setting (`voice_ptt_shortcut`).
//!   Holding it sends `voice-ptt` {state: "pressed"} to the main window, which records, and
//!   letting go sends {state: "released"}; pressing it also shows the overlay.
//! - A stop shortcut, registered ONLY while SwarmAI operates an app (a `computer_lease` is
//!   active) and unregistered when the lease ends, so it never holds the key otherwise. The
//!   main window decides when (desktop/src/voice/stopShortcut.ts, which tracks the leases);
//!   this module registers and unregisters on its word. Pressing it calls the backend's
//!   `POST /api/computer/stop` from here (no webview in the path) and tells the windows.
//! - The overlay: a small transparent, always-on-top window that never takes focus
//!   (`focusable(false)`: macOS orders it front without making it key, so the app the person
//!   is in keeps the keyboard). It loads the same frontend; main.tsx renders only the overlay
//!   when the window's label is `voice-overlay`.

use serde_json::json;
use std::sync::Mutex;
use tauri::utils::config::WebviewUrl;
use tauri::webview::WebviewWindowBuilder;
use tauri::{AppHandle, Emitter, Manager, Runtime, WebviewWindow};
use tauri_plugin_global_shortcut::{GlobalShortcutExt, Shortcut, ShortcutEvent, ShortcutState};

pub use crate::voice_policy::OVERLAY_LABEL;
const MAIN_LABEL: &str = "main";
/// To the main window: the push-to-talk key went down or up.
const PTT_EVENT: &str = "voice-ptt";
/// To every window: the person pressed the stop shortcut (the backend was already called).
const STOP_EVENT: &str = "computer-stop-pressed";
const OVERLAY_WIDTH: f64 = 380.0;
const OVERLAY_HEIGHT: f64 = 116.0;
const OVERLAY_TOP_MARGIN: f64 = 48.0;

/// The shortcuts this shell holds now. `ptt` / `stop` are read by the key handler on the main
/// thread, so they are only ever locked for a read or a store, never across a plugin call: the
/// plugin's register runs on the main thread and waits for it, and a key event landing on a
/// held lock there would hang the app. `ops` puts the commands one after another while they
/// talk to the plugin; the key handler never takes it.
#[derive(Default)]
pub struct VoiceState {
    ptt: Mutex<Option<Shortcut>>,
    stop: Mutex<Option<Shortcut>>,
    ops: tokio::sync::Mutex<()>,
}

fn parse(accelerator: &str) -> Result<Shortcut, String> {
    if let Some(why) = crate::voice_policy::shortcut_refusal(accelerator.trim()) {
        return Err(why);
    }
    accelerator
        .trim()
        .parse::<Shortcut>()
        .map_err(|e| format!("'{}' is not a shortcut this system can register: {}", accelerator, e))
}

fn held(slot: &Mutex<Option<Shortcut>>) -> Option<Shortcut> {
    slot.lock().map(|s| *s).unwrap_or(None)
}

fn store(slot: &Mutex<Option<Shortcut>>, value: Option<Shortcut>) {
    if let Ok(mut s) = slot.lock() {
        *s = value;
    }
}

fn same_window(window: &tauri::Window, label: &str) -> Result<(), String> {
    if window.label() == label {
        Ok(())
    } else {
        Err(format!("this command is for the {} window only", label))
    }
}

/// The global-shortcut plugin with this module's handler.
pub fn plugin<R: Runtime>() -> tauri::plugin::TauriPlugin<R> {
    tauri_plugin_global_shortcut::Builder::new()
        .with_handler(|app, shortcut, event| on_shortcut(app, shortcut, event))
        .build()
}

fn on_shortcut<R: Runtime>(app: &AppHandle<R>, shortcut: &Shortcut, event: ShortcutEvent) {
    let state = app.state::<VoiceState>();
    let is_ptt = held(&state.ptt).as_ref() == Some(shortcut);
    let is_stop = held(&state.stop).as_ref() == Some(shortcut);
    if is_ptt {
        let pressed = event.state() == ShortcutState::Pressed;
        if pressed {
            // off the event-loop callback: making a webview window from inside it can deadlock
            // (Windows, WebView2), and the main window's own show call comes after it anyway
            let handle = app.clone();
            tauri::async_runtime::spawn(async move {
                if let Err(e) = show_overlay(&handle) {
                    eprintln!("[voice] the overlay could not be shown: {}", e);
                }
            });
        }
        let _ = app.emit_to(
            MAIN_LABEL,
            PTT_EVENT,
            json!({ "state": if pressed { "pressed" } else { "released" } }),
        );
    } else if is_stop && event.state() == ShortcutState::Pressed {
        let handle = app.clone();
        tauri::async_runtime::spawn(async move {
            let result = post_computer_stop(&handle).await;
            if let Err(e) = &result {
                eprintln!("[voice] stop: {}", e);
            }
            let _ = handle.emit(STOP_EVENT, json!({ "ok": result.is_ok() }));
        });
    }
}

// The commands are async: they run off the main thread, so the plugin's register (which runs
// on the main thread and waits for it) and a window being made never block the event loop.
/// Register the push-to-talk shortcut (the main window, from the person's setting). The one
/// held before is released first; when the new one cannot be registered (taken by another app,
/// or not a shortcut) the old one is registered again and the reason returned.
#[tauri::command]
pub async fn voice_set_ptt_shortcut(
    window: tauri::Window,
    app: AppHandle,
    state: tauri::State<'_, VoiceState>,
    accelerator: String,
) -> Result<(), String> {
    same_window(&window, MAIN_LABEL)?;
    let next = parse(&accelerator)?;
    let _ops = state.ops.lock().await;
    let old = held(&state.ptt);
    if old == Some(next) {
        return Ok(());
    }
    let gs = app.global_shortcut();
    if let Some(old) = old {
        let _ = gs.unregister(old);
        store(&state.ptt, None);
    }
    match gs.register(next) {
        Ok(()) => {
            store(&state.ptt, Some(next));
            Ok(())
        }
        Err(e) => {
            if let Some(old) = old {
                if gs.register(old).is_ok() {
                    store(&state.ptt, Some(old));
                }
            }
            Err(format!("'{}' could not be registered: {}", accelerator, e))
        }
    }
}

/// Register (`active`) or unregister the stop shortcut. Called by the main window when the
/// first lease starts and when the last one ends; idempotent both ways.
#[tauri::command]
pub async fn voice_set_stop_shortcut(
    window: tauri::Window,
    app: AppHandle,
    state: tauri::State<'_, VoiceState>,
    active: bool,
    accelerator: String,
) -> Result<(), String> {
    same_window(&window, MAIN_LABEL)?;
    let _ops = state.ops.lock().await;
    let gs = app.global_shortcut();
    let old = held(&state.stop);
    if !active {
        if let Some(old) = old {
            gs.unregister(old).map_err(|e| e.to_string())?;
            store(&state.stop, None);
        }
        return Ok(());
    }
    let next = parse(&accelerator)?;
    if old == Some(next) {
        return Ok(());
    }
    if let Some(old) = old {
        let _ = gs.unregister(old);
        store(&state.stop, None);
    }
    gs.register(next)
        .map_err(|e| format!("'{}' could not be registered: {}", accelerator, e))?;
    store(&state.stop, Some(next));
    Ok(())
}

/// The overlay window, made on first use (hidden).
fn overlay<R: Runtime>(app: &AppHandle<R>) -> tauri::Result<WebviewWindow<R>> {
    if let Some(w) = app.get_webview_window(OVERLAY_LABEL) {
        return Ok(w);
    }
    let url = {
        #[cfg(debug_assertions)]
        {
            WebviewUrl::External("http://localhost:1420".parse().unwrap())
        }
        #[cfg(not(debug_assertions))]
        {
            WebviewUrl::default()
        }
    };
    let builder = WebviewWindowBuilder::new(app, OVERLAY_LABEL, url)
        .title("SwarmAI Voice")
        .inner_size(OVERLAY_WIDTH, OVERLAY_HEIGHT)
        .resizable(false)
        .decorations(false)
        .always_on_top(true)
        .visible_on_all_workspaces(true)
        .skip_taskbar(true)
        .shadow(false)
        .focused(false)
        .focusable(false)
        .accept_first_mouse(true)
        .visible(false)
        .transparent(true)
        // the overlay shows the app's own page only: never navigates anywhere else
        .on_navigation(|url: &tauri::Url| match url.scheme() {
            "tauri" | "asset" => true,
            "http" | "https" => matches!(url.host_str(), Some("localhost") | Some("tauri.localhost")),
            _ => false,
        });
    let window = builder.build()?;
    if let Ok(Some(monitor)) = window.primary_monitor() {
        let scale = monitor.scale_factor();
        let size = monitor.size().to_logical::<f64>(scale);
        let origin = monitor.position().to_logical::<f64>(scale);
        let x = origin.x + (size.width - OVERLAY_WIDTH) / 2.0;
        let y = origin.y + OVERLAY_TOP_MARGIN;
        let _ = window.set_position(tauri::LogicalPosition::new(x, y));
    }
    Ok(window)
}

fn show_overlay<R: Runtime>(app: &AppHandle<R>) -> tauri::Result<()> {
    // show() orders the window front; focusable(false) keeps it from becoming key
    overlay(app)?.show()
}

#[tauri::command]
pub async fn voice_overlay_show(app: AppHandle) -> Result<(), String> {
    show_overlay(&app).map_err(|e| e.to_string())
}

#[tauri::command]
pub async fn voice_overlay_hide(app: AppHandle) -> Result<(), String> {
    match app.get_webview_window(OVERLAY_LABEL) {
        Some(w) => w.hide().map_err(|e| e.to_string()),
        None => Ok(()),
    }
}

/// `POST /api/computer/stop` with the person key: ends the current computer-use lease and
/// makes the running tool call return at once (the backend's side, design §3.1).
async fn post_computer_stop<R: Runtime>(app: &AppHandle<R>) -> Result<u16, String> {
    let state_port = {
        let state = app.state::<crate::SharedBackendState>();
        let port = state.lock().await.port;
        port
    };
    let port = crate::person_key_port(state_port, cfg!(debug_assertions));
    if crate::person_key().is_none() {
        let _ = crate::claim_person_key(port).await;
    }
    let client = reqwest::Client::builder()
        .timeout(std::time::Duration::from_secs(10))
        .no_proxy()
        .build()
        .map_err(|e| e.to_string())?;
    let mut req = client
        .post(format!("http://127.0.0.1:{}/api/computer/stop", port))
        .header("Content-Type", "application/json")
        .body("{}");
    if let Some(k) = crate::person_key() {
        req = req.header(crate::CALLER_KEY_HEADER, k);
    }
    let status = req.send().await.map_err(|e| e.to_string())?.status();
    if status.is_success() {
        Ok(status.as_u16())
    } else {
        Err(format!("the backend answered {} to POST /api/computer/stop", status))
    }
}

/// The overlay's Stop button and the main window: the same call the stop shortcut makes.
#[tauri::command]
pub async fn computer_stop(app: AppHandle) -> Result<u16, String> {
    post_computer_stop(&app).await
}
