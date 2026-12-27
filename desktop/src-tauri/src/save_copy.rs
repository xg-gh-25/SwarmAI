//! A copy of the file shown in the Canvas, saved into a folder the person picks
//! (app-level Tauri command, called by desktop/src/components/file-viewer/utils/saveCopy.ts).
//!
//! The command shows the folder dialog itself and only ever creates a new file in what was
//! picked there. The webview is therefore given no permission to write files: a script in it
//! can neither choose the folder nor replace a file, and the dialog says itself what it is for. (The fs plugin's own write permission would
//! reach every file and folder ever picked in, or dropped on, the app since it started.)

use std::borrow::Cow;
use std::fs::{self, OpenOptions};
use std::io::{self, Write};
use std::path::{Path, PathBuf};
use tauri::ipc::{InvokeBody, Request};
use tauri_plugin_dialog::DialogExt;

/// What to ask and what to call the file; the `ask` header, as JSON in ASCII. The request's
/// body is the file's bytes.
#[derive(serde::Deserialize)]
struct Ask {
    name: String,
    /// The app's language, for the dialog's title.
    lang: String,
    /// Where the dialog opens: the folder of the last copy.
    start: Option<String>,
}

/// "report.md", then "report 2.md", "report 3.md"; ".env", then ".env 2".
fn numbered(name: &str, n: u32) -> String {
    if n == 1 {
        return name.to_string();
    }
    match name.rfind('.') {
        Some(dot) if dot > 0 => format!("{} {}{}", &name[..dot], n, &name[dot..]),
        _ => format!("{} {}", name, n),
    }
}

/// Whether `name` is a plain file name: nothing that leads out of the folder and, on Windows,
/// nothing that is another thing than a file there: a stream of an existing file
/// ("a.txt:b"), a device ("NUL.txt"), or a name the system writes differently.
fn is_file_name(name: &str, windows: bool) -> bool {
    if Path::new(name).file_name().and_then(|f| f.to_str()) != Some(name) {
        return false;
    }
    if !windows {
        return true;
    }
    let stem = name.split('.').next().unwrap_or("").trim().to_ascii_uppercase();
    let numbered_port = (stem.starts_with("COM") || stem.starts_with("LPT")) && stem.chars().count() == 4;
    !(name.contains(|c: char| c.is_control() || "<>:\"/\\|?*".contains(c))
        || name.ends_with(['.', ' '])
        || numbered_port
        || ["CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"].contains(&stem.as_str()))
}

/// The dialog says which file is saved, in the app's own words and not the page's.
fn title(name: &str, lang: &str) -> String {
    if lang.starts_with("zh") {
        format!("把“{}”的副本存到哪里", name)
    } else {
        format!("Where to save a copy of “{}”", name)
    }
}

/// Writes `bytes` as a new file in `folder`, under the first free name. `create_new` makes
/// the check and the creation one step, so a file that appears meanwhile is never replaced.
fn write_new(folder: &Path, name: &str, bytes: &[u8]) -> io::Result<PathBuf> {
    if !is_file_name(name, cfg!(windows)) {
        return Err(io::Error::new(io::ErrorKind::InvalidInput, "not a file name"));
    }
    for n in 1..10_000 {
        let target = folder.join(numbered(name, n));
        let mut file = match OpenOptions::new().write(true).create_new(true).open(&target) {
            Ok(file) => file,
            Err(e) if e.kind() == io::ErrorKind::AlreadyExists => continue,
            Err(e) => return Err(e),
        };
        if let Err(e) = file.write_all(bytes) {
            drop(file);
            let _ = fs::remove_file(&target); // half a copy, made just now
            return Err(e);
        }
        return Ok(target);
    }
    Err(io::Error::new(io::ErrorKind::AlreadyExists, "no free name"))
}

/// Asks for a folder and saves the copy there. `None`: the person picked no folder.
#[tauri::command]
pub async fn save_copy(window: tauri::WebviewWindow, request: Request<'_>) -> Result<Option<String>, String> {
    let ask: Ask = request
        .headers()
        .get("ask")
        .and_then(|h| h.to_str().ok())
        .and_then(|h| serde_json::from_str(h).ok())
        .ok_or("save_copy: no file name given")?;
    if !is_file_name(&ask.name, cfg!(windows)) {
        return Err("save_copy: not a file name".into());
    }
    let bytes: Cow<[u8]> = match request.body() {
        InvokeBody::Raw(bytes) => Cow::Borrowed(bytes),
        // the bridge's fallback when its own protocol is unavailable
        InvokeBody::Json(list) => Cow::Owned(serde_json::from_value(list.clone()).map_err(|_| "save_copy: no file content given")?),
    };
    let mut dialog = window.dialog().file().set_title(title(&ask.name, &ask.lang));
    #[cfg(any(windows, target_os = "macos"))]
    {
        dialog = dialog.set_parent(&window);
    }
    // not a network path: looking at one already contacts the machine it names
    if let Some(start) = ask.start.filter(|s| !s.starts_with("\\\\") && !s.starts_with("//") && Path::new(s).is_dir()) {
        dialog = dialog.set_directory(start);
    }
    let Some(folder) = dialog.blocking_pick_folder() else { return Ok(None) };
    let folder = folder.into_path().map_err(|e| e.to_string())?;
    let saved = write_new(&folder, &ask.name, &bytes).map_err(|e| format!("save_copy: {}", e))?;
    Ok(Some(saved.to_string_lossy().into_owned()))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn folder(name: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!("swarm-save-copy-{}-{}", std::process::id(), name));
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn a_second_save_to_the_same_folder_leaves_the_first_alone() {
        let dir = folder("twice");
        for (text, name) in [("one", "a.report.md"), ("two", "a.report 2.md"), ("three", "a.report 3.md")] {
            assert_eq!(write_new(&dir, "a.report.md", text.as_bytes()).unwrap(), dir.join(name));
        }
        assert_eq!(fs::read_to_string(dir.join("a.report.md")).unwrap(), "one");
        assert_eq!(fs::read_to_string(dir.join("a.report 2.md")).unwrap(), "two");
        fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn a_name_that_starts_with_a_dot_or_has_no_ending_is_saved_too() {
        let dir = folder("dot");
        for name in [".env", "LICENSE"] {
            assert_eq!(write_new(&dir, name, b"x").unwrap(), dir.join(name));
            assert_eq!(write_new(&dir, name, b"y").unwrap(), dir.join(format!("{} 2", name)));
        }
        fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn on_windows_a_stream_or_a_device_is_no_file_name() {
        for name in ["report.docx:x", "NUL", "nul.txt", "com1.md", "LPT9", "a.md.", "a.md ", "a?.md", "a\\b.md"] {
            assert!(!is_file_name(name, true), "{:?} was taken", name);
        }
        for name in ["report 2.docx", "计划.md", ".env", "company.md", "console.log"] {
            assert!(is_file_name(name, true), "{:?} was refused", name);
        }
        assert!(is_file_name("Why? 10:30.md", false)); // an ordinary name on macOS and Linux
    }

    #[test]
    fn the_dialog_names_the_file() {
        assert_eq!(title("a.md", "en"), "Where to save a copy of “a.md”");
        assert_eq!(title("a.md", "zh-CN"), "把“a.md”的副本存到哪里");
    }

    #[test]
    fn a_name_that_leads_out_of_the_folder_is_refused() {
        let dir = folder("out");
        for name in ["", "..", "../x.md", "a/b.md", "/tmp/x.md"] {
            assert!(write_new(&dir, name, b"x").is_err(), "{:?} was written", name);
        }
        assert_eq!(fs::read_dir(&dir).unwrap().count(), 0);
        fs::remove_dir_all(dir).unwrap();
    }
}
