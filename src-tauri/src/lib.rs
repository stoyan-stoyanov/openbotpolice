//! Sensor's desktop shell: starts the engine, shows the window, keeps the menu bar indicator and
//! notifications going, and stops the engine on quit. Closing the window leaves Sensor watching
//! from the menu bar.
//!
//! - `engine`: the Python engine's process, and how the shell asks it things.
//! - `tray`: the menu bar indicator, or the tray icon on Linux.
//! - `notifications`: a notification for each new finding.
//! - `menu` (macOS): the menu bar's commands, which go to the page.
//! - `glass` (macOS): Liquid Glass controls over the page, and the backdrop behind it.

use std::sync::{Mutex, MutexGuard, PoisonError};

use tauri::{Manager, RunEvent};

#[cfg(not(any(target_os = "macos", target_os = "linux")))]
compile_error!("Sensor's desktop shell runs on macOS and Linux.");

mod engine;
#[cfg(target_os = "macos")]
mod glass;
#[cfg(target_os = "macos")]
mod menu;
mod notifications;
mod tray;

/// Each lock here guards data that a panic can't leave half-changed, so a lock whose holder
/// panicked is used as it is rather than taking the app down too.
pub(crate) fn lock<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex.lock().unwrap_or_else(PoisonError::into_inner)
}

pub(crate) fn show_window(app: &tauri::AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.unminimize();
        let _ = window.show();
        let _ = window.set_focus();
    }
}

/// Restart into an installed update through normal app exit so the Python engine stops cleanly.
#[tauri::command]
fn restart_app(app: tauri::AppHandle) {
    app.request_restart();
}

pub fn run() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_opener::init())
        .plugin(tauri_plugin_updater::Builder::new().build())
        .plugin(tauri_plugin_window_state::Builder::default().build())
        .plugin(tauri_plugin_single_instance::init(|app, _, _| {
            show_window(app)
        }))
        .invoke_handler(tauri::generate_handler![
            engine::backend_info,
            engine::backend_status,
            restart_app,
            #[cfg(target_os = "macos")]
            menu::set_menu,
            #[cfg(target_os = "macos")]
            glass::glass_install,
            #[cfg(target_os = "macos")]
            glass::glass_layout,
            #[cfg(target_os = "macos")]
            glass::glass_focus_search,
            #[cfg(target_os = "macos")]
            glass::glass_set_search,
        ])
        .setup(|app| {
            #[cfg(target_os = "macos")]
            menu::install(app.handle())?;
            // `setup` runs when `app.run` below starts, after the engine's state is managed.
            let engine = app.state::<engine::Process>().engine().clone();
            notifications::start(app.handle(), engine.clone());
            tray::start(app.handle(), engine);
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("failed to build Sensor");

    // Before any window: the build above ran the single-instance check, so a second launch has
    // exited by now and never starts a second engine on the same data.
    let engine = engine::start(app.handle()).expect("failed to start Sensor's engine");
    app.manage(engine);

    app.run(|app, event| match event {
        // Closing the window keeps Sensor watching from the menu bar.
        RunEvent::WindowEvent {
            label,
            event: tauri::WindowEvent::CloseRequested { api, .. },
            ..
        } if label == "main" => {
            api.prevent_close();
            if let Some(window) = app.get_webview_window("main") {
                let _ = window.hide();
            }
        }
        #[cfg(target_os = "macos")]
        RunEvent::Reopen { .. } => show_window(app),
        RunEvent::Exit => {
            if let Some(engine) = app.try_state::<engine::Process>() {
                engine.stop();
            }
        }
        _ => {}
    });
}
