//! The menu bar indicator, or the tray icon on Linux: Sensor's mark, the number of open issues
//! beside it on macOS, and a menu to open the window, pause or resume watching, and quit. It
//! stays current while the window is closed by asking the engine for its status and letting the
//! engine hold the request until something changes, so an idle Sensor makes one request every
//! half minute. It comes and goes with Settings › General › Show in the menu bar.

use std::sync::Mutex;
use std::time::Duration;

use serde::Deserialize;
use serde_json::Value;
use tauri::image::Image;
use tauri::menu::{Menu, MenuItem, PredefinedMenuItem};
use tauri::tray::{TrayIcon, TrayIconBuilder};
use tauri::{AppHandle, Wry};

use crate::engine::{Engine, HELD, QUICK, RETRY, WAIT_SECONDS};
use crate::lock;

const TRAY: &str = "sensor";
/// The menu's items. Every menu handler sees every menu's events, the app menu's (`menu.rs`) too,
/// so these can't share an id with anything there.
const STATE: &str = "tray-state";
const OPEN: &str = "tray-open";
const PAUSE: &str = "tray-pause";
const QUIT: &str = "tray-quit";
/// After an answer, a moment before asking again, so a burst of changes is one update.
const SETTLE: Duration = Duration::from_millis(300);

#[cfg(target_os = "macos")]
mod platform {
    /// A template image: black on clear, which the menu bar tints for light and dark.
    pub const TEMPLATE: bool = true;
    pub const ICON: &[u8] = include_bytes!("../icons/tray.png");
    pub const ALERT: &[u8] = include_bytes!("../icons/tray-alert.png");

    pub fn supported() -> bool {
        true
    }
}

#[cfg(target_os = "linux")]
mod platform {
    use std::sync::OnceLock;

    /// The app's own icon, which reads on light and dark panels alike.
    pub const TEMPLATE: bool = false;
    pub const ICON: &[u8] = include_bytes!("../icons/tray-linux.png");
    pub const ALERT: &[u8] = include_bytes!("../icons/tray-alert-linux.png");

    /// Whether the AppIndicator library the tray needs is installed. Tauri's tray panics, taking
    /// the app with it, when it can't load one; these are the names it tries.
    pub fn supported() -> bool {
        static FOUND: OnceLock<bool> = OnceLock::new();
        *FOUND.get_or_init(|| {
            let found = [
                c"libayatana-appindicator3.so.1",
                c"libappindicator3.so.1",
                c"libayatana-appindicator3.so",
                c"libappindicator3.so",
            ]
            .iter()
            .any(|name| {
                // SAFETY: `name` is a NUL-terminated string. Loading runs the library's own
                // set-up, as the tray loading it would; it's never unloaded.
                !unsafe { libc::dlopen(name.as_ptr(), libc::RTLD_LAZY) }.is_null()
            });
            if !found {
                eprintln!("[tray] no AppIndicator library; the tray icon is off");
            }
            found
        })
    }
}

#[derive(Deserialize)]
struct Reply {
    #[serde(flatten)]
    status: Status,
    #[serde(default)]
    version: u64,
}

#[derive(Deserialize, Clone, PartialEq, Default)]
struct Status {
    enabled: bool,
    onboarded: bool,
    menu_bar: bool,
    open: u32,
    working: u32,
    reviewing: u32,
    failing: bool,
}

/// The menu items that change with the status, while the icon is shown.
#[derive(Clone)]
struct Items {
    state: MenuItem<Wry>,
    pause: MenuItem<Wry>,
}

static ITEMS: Mutex<Option<Items>> = Mutex::new(None);

fn plural(count: u32, one: &str, many: &str) -> String {
    format!("{count} {}", if count == 1 { one } else { many })
}

/// The menu's first line: what Sensor is doing now.
fn describe(status: &Status) -> String {
    if !status.onboarded {
        "Not set up yet".into()
    } else if !status.enabled {
        "Paused".into()
    } else if status.failing {
        "A review failed".into()
    } else if status.open > 0 {
        plural(status.open, "open issue", "open issues")
    } else if status.reviewing > 0 {
        "Reviewing…".into()
    } else if status.working > 0 {
        format!("Watching {}", plural(status.working, "session", "sessions"))
    } else {
        "Watching".into()
    }
}

pub fn start(app: &AppHandle, engine: Engine) {
    // One handler for as long as the app runs. The tray's builder takes one too, but it stays
    // when the tray is removed, so each time the tray came back another handler ran.
    let pausing = engine.clone();
    app.on_menu_event(move |app, event| match event.id().as_ref() {
        OPEN => crate::show_window(app),
        PAUSE => {
            let engine = pausing.clone();
            tauri::async_runtime::spawn(async move {
                if let Err(error) = toggle_watching(&engine).await {
                    eprintln!("[tray] {error}");
                }
            });
        }
        QUIT => app.exit(0),
        _ => {}
    });
    let app = app.clone();
    tauri::async_runtime::spawn(async move {
        let mut shown: Option<Status> = None;
        let mut version: Option<u64> = None;
        loop {
            let Some(reply) = fetch(&engine, version).await else {
                version = None;
                tokio::time::sleep(RETRY).await;
                continue;
            };
            version = Some(reply.version);
            if shown.as_ref() != Some(&reply.status) {
                match show(&app, &reply.status, shown.as_ref()) {
                    Ok(()) => shown = Some(reply.status),
                    Err(error) => eprintln!("[tray] {error}"),
                }
            }
            tokio::time::sleep(SETTLE).await;
        }
    });
}

/// Show the icon for this status, or remove it when it's turned off.
/// Only what changed since `before` is set again: each change is a trip to the main thread.
fn show(app: &AppHandle, status: &Status, before: Option<&Status>) -> tauri::Result<()> {
    if !status.menu_bar || !platform::supported() {
        return remove(app);
    }
    let (tray, before) = match app.tray_by_id(TRAY) {
        Some(tray) => (tray, before),
        None => (build(app)?, None),
    };
    let alert = |s: &Status| s.open > 0 || s.failing;
    if before.map(alert) != Some(alert(status)) {
        let icon = Image::from_bytes(if alert(status) {
            platform::ALERT
        } else {
            platform::ICON
        })?;
        if platform::TEMPLATE {
            tray.set_icon_templated(Some(icon))?;
        } else {
            tray.set_icon(Some(icon))?;
        }
    }
    // macOS shows a title beside the icon; elsewhere the tooltip carries it.
    if before.map(|b| b.open) != Some(status.open) {
        let count = (status.open > 0).then(|| status.open.to_string());
        tray.set_title(count.as_deref())?;
    }
    let line = describe(status);
    tray.set_tooltip(Some(format!("Open Bot Police: {line}")))?;
    // A copy, so the lock isn't held while each change waits for the main thread.
    let items = lock(&ITEMS).clone();
    if let Some(items) = items {
        items.state.set_text(line)?;
        items.pause.set_text(if status.enabled {
            "Pause watching"
        } else {
            "Resume watching"
        })?;
        items.pause.set_enabled(status.onboarded)?;
    }
    Ok(())
}

/// Tauri builds and changes the icon on the main thread, but a removed icon is dropped on the
/// thread that removes it, and AppKit stops the app when a status item goes away off the main
/// thread. This runs on the status poll's thread, so the removal, and the menu items that go with
/// the icon, move to the main one.
fn remove(app: &AppHandle) -> tauri::Result<()> {
    let items = lock(&ITEMS).take();
    if items.is_none() && app.tray_by_id(TRAY).is_none() {
        return Ok(());
    }
    let handle = app.clone();
    app.run_on_main_thread(move || {
        handle.remove_tray_by_id(TRAY);
        drop(items);
    })
}

/// The icon and its menu; what the menu's items do is `start`'s handler.
fn build(app: &AppHandle) -> tauri::Result<TrayIcon> {
    let state = MenuItem::with_id(app, STATE, "Starting…", false, None::<&str>)?;
    let open = MenuItem::with_id(app, OPEN, "Show Open Bot Police", true, None::<&str>)?;
    let pause = MenuItem::with_id(app, PAUSE, "Pause watching", true, None::<&str>)?;
    let quit = MenuItem::with_id(app, QUIT, "Quit Open Bot Police", true, None::<&str>)?;
    let menu = Menu::with_items(
        app,
        &[
            &state,
            &PredefinedMenuItem::separator(app)?,
            &open,
            &pause,
            &PredefinedMenuItem::separator(app)?,
            &quit,
        ],
    )?;
    let icon = Image::from_bytes(platform::ICON)?;
    let builder = TrayIconBuilder::with_id(TRAY);
    let builder = if platform::TEMPLATE {
        builder.icon_templated(icon)
    } else {
        builder.icon(icon)
    };
    let tray = builder
        .tooltip("Open Bot Police")
        .menu(&menu)
        .show_menu_on_left_click(true)
        .build(app)?;
    *lock(&ITEMS) = Some(Items { state, pause });
    Ok(tray)
}

/// The status; with the `version` last seen, once it has changed or the engine stops waiting.
async fn fetch(engine: &Engine, version: Option<u64>) -> Option<Reply> {
    let query = match version {
        Some(version) => vec![
            ("version", version.to_string()),
            ("wait", WAIT_SECONDS.to_string()),
        ],
        None => vec![],
    };
    engine.get_json("/api/status", &query, HELD).await.ok()
}

/// Pause watching, or resume it: the engine's settings with `enabled` flipped.
async fn toggle_watching(engine: &Engine) -> Result<(), String> {
    let mut settings: Value = engine.get_json("/api/settings", &[], QUICK).await?;
    let enabled = settings["enabled"].as_bool().unwrap_or(true);
    settings["enabled"] = Value::Bool(!enabled);
    engine.put_json("/api/settings", &settings).await
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_menu_says_what_matters_most() {
        let watching = Status {
            enabled: true,
            onboarded: true,
            menu_bar: true,
            ..Status::default()
        };
        assert_eq!(describe(&watching), "Watching");
        assert_eq!(
            describe(&Status {
                working: 2,
                ..watching.clone()
            }),
            "Watching 2 sessions"
        );
        assert_eq!(
            describe(&Status {
                open: 1,
                working: 2,
                ..watching.clone()
            }),
            "1 open issue"
        );
        assert_eq!(
            describe(&Status {
                enabled: false,
                open: 3,
                ..watching
            }),
            "Paused"
        );
    }
}
