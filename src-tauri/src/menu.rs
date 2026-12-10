//! The menu bar, as macOS apps have one: every command, with its shortcut. A command goes to the
//! window's page, which says which commands apply now; the rest are dimmed.

use std::collections::HashMap;

use tauri::menu::{Menu, MenuItem, PredefinedMenuItem, Submenu, WINDOW_SUBMENU_ID};
use tauri::{AppHandle, Emitter, Manager, Wry};

/// The app's own commands: id, title, shortcut. Keep the ids in sync with `Command` in
/// frontend/src/sensor/menu.ts.
const COMMANDS: &[(&str, &str, Option<&str>)] = &[
    ("settings", "Settings…", Some("CmdOrCtrl+,")),
    ("find", "Find…", Some("CmdOrCtrl+F")),
    ("back", "Back", Some("CmdOrCtrl+[")),
    ("overview", "Overview", Some("Shift+CmdOrCtrl+H")),
    ("send", "Send Fix to Agent", Some("CmdOrCtrl+Enter")),
    ("copy-prompt", "Copy Fix Prompt", Some("Alt+CmdOrCtrl+C")),
    ("copy-markdown", "Copy as Markdown", None),
    ("ignore", "Ignore", Some("CmdOrCtrl+Backspace")),
    ("reopen", "Reopen", None),
    ("previous", "Previous Issue", Some("CmdOrCtrl+Up")),
    ("next", "Next Issue", Some("CmdOrCtrl+Down")),
    ("sidebar", "Toggle Sidebar", Some("Ctrl+CmdOrCtrl+S")),
];

/// The commands' menu items, to dim or not as the page says.
pub struct Commands {
    items: HashMap<&'static str, MenuItem<Wry>>,
}

pub fn install(app: &AppHandle) -> tauri::Result<()> {
    let mut items = HashMap::new();
    for (id, title, shortcut) in COMMANDS {
        // Dimmed until the window in front says which apply there.
        items.insert(
            *id,
            MenuItem::with_id(app, *id, *title, *id == "settings", *shortcut)?,
        );
    }
    let separator = || PredefinedMenuItem::separator(app);
    let item = |id: &str| &items[id];

    let sensor = Submenu::with_items(
        app,
        "Open Bot Police",
        true,
        &[
            &PredefinedMenuItem::about(app, Some("About Open Bot Police"), None)?,
            &separator()?,
            item("settings"),
            &separator()?,
            &PredefinedMenuItem::services(app, None)?,
            &separator()?,
            &PredefinedMenuItem::hide(app, Some("Hide Open Bot Police"))?,
            &PredefinedMenuItem::hide_others(app, None)?,
            &PredefinedMenuItem::show_all(app, None)?,
            &separator()?,
            &PredefinedMenuItem::quit(app, Some("Quit Open Bot Police"))?,
        ],
    )?;
    let edit = Submenu::with_items(
        app,
        "Edit",
        true,
        &[
            &PredefinedMenuItem::undo(app, None)?,
            &PredefinedMenuItem::redo(app, None)?,
            &separator()?,
            &PredefinedMenuItem::cut(app, None)?,
            &PredefinedMenuItem::copy(app, None)?,
            &PredefinedMenuItem::paste(app, None)?,
            &PredefinedMenuItem::select_all(app, None)?,
            &separator()?,
            item("find"),
        ],
    )?;
    let view = Submenu::with_items(
        app,
        "View",
        true,
        &[
            item("sidebar"),
            &separator()?,
            &PredefinedMenuItem::fullscreen(app, None)?,
        ],
    )?;
    let go = Submenu::with_items(app, "Go", true, &[item("back"), item("overview")])?;
    let issue = Submenu::with_items(
        app,
        "Issue",
        true,
        &[
            item("send"),
            item("copy-prompt"),
            item("copy-markdown"),
            &separator()?,
            item("ignore"),
            item("reopen"),
            &separator()?,
            item("previous"),
            item("next"),
        ],
    )?;
    let window = Submenu::with_id_and_items(
        app,
        WINDOW_SUBMENU_ID,
        "Window",
        true,
        &[
            &PredefinedMenuItem::minimize(app, None)?,
            &PredefinedMenuItem::maximize(app, Some("Zoom"))?,
            &separator()?,
            &PredefinedMenuItem::close_window(app, None)?,
            &separator()?,
            &PredefinedMenuItem::bring_all_to_front(app, None)?,
        ],
    )?;
    app.set_menu(Menu::with_items(
        app,
        &[&sensor, &edit, &view, &go, &issue, &window],
    )?)?;
    app.manage(Commands { items });

    app.on_menu_event(|app, event| {
        let id = event.id().as_ref();
        if !COMMANDS.iter().any(|command| command.0 == id) {
            return;
        }
        // The window may be closed to the menu bar: it comes forward to show what the command did.
        crate::show_window(app);
        let _ = app.emit_to("main", "menu", id.to_string());
    });
    Ok(())
}

/// The page says which commands apply now.
#[tauri::command]
pub async fn set_menu(app: AppHandle, enabled: HashMap<String, bool>) -> Result<(), String> {
    let Some(commands) = app.try_state::<Commands>() else {
        return Ok(());
    };
    for (id, item) in &commands.items {
        item.set_enabled(enabled.get(*id) == Some(&true))
            .map_err(|error| error.to_string())?;
    }
    Ok(())
}
