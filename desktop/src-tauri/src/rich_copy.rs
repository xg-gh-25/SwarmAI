//! A formatted copy, put on the system clipboard by the shell (app-level Tauri command, called by
//! desktop/src/utils/clipboard.ts for a long document).
//!
//! The page can do it itself, and does for a short one. But WebKit makes a page of any HTML it is
//! given for the clipboard, to look through it, on the page's own thread: 0.6 s for a document of
//! 2 MB, in which nothing on the page moves. Here it costs the page only the handing over.

use std::sync::Mutex;

/// Kept while the app runs: on Linux the clipboard's content is served by the program that put it
/// there, and is gone with this value.
static CLIPBOARD: Mutex<Option<arboard::Clipboard>> = Mutex::new(None);

fn put(html: String, text: String) -> Result<(), String> {
    // (a copy that panicked leaves nothing half done here)
    let mut kept = CLIPBOARD.lock().unwrap_or_else(|e| e.into_inner());
    let clipboard = match kept.take() {
        Some(c) => kept.insert(c),
        None => kept.insert(arboard::Clipboard::new().map_err(|e| format!("no clipboard: {}", e))?),
    };
    clipboard.set_html(html, Some(text)).map_err(|e| format!("the clipboard was not written: {}", e))
}

/// `html` for a program that takes formatted text, `text` for any other.
#[tauri::command]
pub async fn copy_rich_to_clipboard(html: String, text: String) -> Result<(), String> {
    tauri::async_runtime::spawn_blocking(move || put(html, text)).await.map_err(|e| e.to_string())?
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Needs a display (`xvfb-run cargo test rich_copy -- --ignored`), and replaces what is on the clipboard.
    #[test]
    #[ignore]
    fn both_forms_are_there_and_a_second_copy_takes_the_place_of_the_first() {
        let long = "<li>\u{4e2d}\u{6587} \u{2611} entry</li>".repeat(100_000);
        put("<p>first</p>".into(), "first".into()).unwrap();
        put(long.clone(), "second \u{4e2d}".into()).unwrap();
        let mut other = arboard::Clipboard::new().unwrap();
        assert_eq!(other.get_text().unwrap(), "second \u{4e2d}");
        assert!(other.get().html().unwrap().contains(&long));
    }
}
