//! Liquid Glass for the toolbar's search field and the sidebar button (macOS 26 and later):
//! AppKit's own controls over the web view, placed where the page lays them out. What the user
//! does in them goes to the page as events. The commands here aren't `async`, so they run on the
//! main thread, which AppKit needs.

use std::ffi::{c_char, c_void, CStr, CString};
use std::sync::OnceLock;

use serde::Deserialize;
use tauri::{AppHandle, Emitter, Manager, WebviewWindow};

static APP: OnceLock<AppHandle> = OnceLock::new();

extern "C" {
    fn sensor_glass_install(
        window: *mut c_void,
        on_search: extern "C" fn(*const c_char),
        on_toggle: extern "C" fn(),
        on_submit: extern "C" fn(),
    ) -> bool;
    fn sensor_glass_layout(layout: *const Layout);
    fn sensor_glass_focus_search();
    fn sensor_glass_set_search(text: *const c_char);
}

fn emit<T: serde::Serialize + Clone>(event: &str, payload: T) {
    if let Some(window) = APP.get().and_then(|app| app.get_webview_window("main")) {
        let _ = window.emit(event, payload);
    }
}

extern "C" fn searched(text: *const c_char) {
    // SAFETY: glass.m passes the field's text as a NUL-terminated string that stays valid until
    // this returns, and it's copied into a String here.
    let text = unsafe { CStr::from_ptr(text) };
    emit("glass-search", text.to_string_lossy().into_owned());
}
extern "C" fn toggled() {
    emit("glass-toggle", ());
}
extern "C" fn submitted() {
    emit("glass-submit", ());
}

/// Where the page wants a control, in its own pixels from the window's top left
/// (`SensorGlassRect` in glass.m).
#[repr(C)]
#[derive(Deserialize, Default, Clone, Copy)]
pub struct Rect {
    x: f64,
    y: f64,
    width: f64,
    height: f64,
}

/// Everything `glass_layout` places, handed to glass.m at once. `SensorGlassLayout` there is the
/// same: keep both in step, with the same fields in the same order.
#[repr(C)]
struct Layout {
    search: Rect,
    toggle: Rect,
    backdrop_x: f64,
    content: [f64; 3],
    sidebar: [f64; 4],
    show_search: bool,
    show_toggle: bool,
    show_backdrop: bool,
    sidebar_open: bool,
}
// glass.m checks the same two numbers.
const _: () = assert!(std::mem::size_of::<Layout>() == 136);
const _: () = assert!(std::mem::offset_of!(Layout, show_search) == 128);

/// Puts the backdrop behind the page and the controls over it; false where there's no Liquid
/// Glass, and the page draws its own controls.
#[tauri::command]
pub fn glass_install(window: WebviewWindow) -> bool {
    let _ = APP.set(window.app_handle().clone());
    let Ok(ns_window) = window.ns_window() else {
        return false;
    };
    // SAFETY: `ns_window` is this window's NSWindow, which outlives the call; the callbacks are
    // functions, there for as long as glass.m keeps them. Like every command here, this runs on
    // the main thread.
    unsafe { sensor_glass_install(ns_window, searched, toggled, submitted) }
}

/// What the shell paints behind the page: where the content starts from the left, its colour, and
/// the sidebar's tint left of it (sRGB and alpha, 0 to 1).
#[derive(Deserialize)]
pub struct Backdrop {
    x: f64,
    color: [f64; 3],
    sidebar: [f64; 4],
}

#[tauri::command]
pub fn glass_layout(
    search: Option<Rect>,
    toggle: Option<Rect>,
    sidebar_open: bool,
    backdrop: Option<Backdrop>,
) {
    let layout = Layout {
        search: search.unwrap_or_default(),
        toggle: toggle.unwrap_or_default(),
        backdrop_x: backdrop.as_ref().map_or(0.0, |b| b.x),
        content: backdrop.as_ref().map_or([0.0; 3], |b| b.color),
        sidebar: backdrop.as_ref().map_or([0.0; 4], |b| b.sidebar),
        show_search: search.is_some(),
        show_toggle: toggle.is_some(),
        show_backdrop: backdrop.is_some(),
        sidebar_open,
    };
    // SAFETY: `layout` has `SensorGlassLayout`'s layout (both sides check it) and outlives the
    // call, which only reads it. This runs on the main thread.
    unsafe { sensor_glass_layout(&layout) }
}

#[tauri::command]
pub fn glass_focus_search() {
    // SAFETY: no arguments; this runs on the main thread.
    unsafe { sensor_glass_focus_search() }
}

#[tauri::command]
pub fn glass_set_search(text: String) {
    if let Ok(text) = CString::new(text.replace('\0', "")) {
        // SAFETY: `text` is NUL-terminated and outlives the call, and glass.m copies it. This
        // runs on the main thread.
        unsafe { sensor_glass_set_search(text.as_ptr()) }
    }
}
