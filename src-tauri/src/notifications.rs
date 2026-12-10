//! Notifications for new findings: macOS's notification center, or the desktop's notification
//! service on Linux. The engine holds one request open until a review keeps a finding; this
//! shows what it returns. A click opens the window on that finding.

use std::sync::OnceLock;

use serde::Deserialize;
use tauri::Emitter;

use crate::engine::{Engine, HELD, RETRY, WAIT_SECONDS};

static APP: OnceLock<tauri::AppHandle> = OnceLock::new();

#[cfg(target_os = "macos")]
mod native {
    use std::ffi::{c_char, c_void, CStr, CString};
    type Sender = tokio::sync::oneshot::Sender<i32>;
    extern "C" {
        fn sensor_notifications_init(callback: extern "C" fn(*const c_char)) -> bool;
        fn sensor_notifications_permission(
            request: bool,
            context: *mut c_void,
            callback: extern "C" fn(*mut c_void, i32),
        );
        fn sensor_notifications_send(
            id: *const c_char,
            title: *const c_char,
            body: *const c_char,
            sound: bool,
            context: *mut c_void,
            callback: extern "C" fn(*mut c_void, i32),
        );
    }
    /// What `sensor_notifications_permission` answers: macOS's `UNAuthorizationStatus`, or -1 when
    /// asking failed. Authorized and the kinds after it (provisional, ephemeral) may notify.
    const AUTHORIZED: i32 = 2;

    extern "C" fn result(context: *mut c_void, value: i32) {
        // SAFETY: `context` is the sender `allowed` or `send` boxed and let go of, and the
        // Objective-C completion calls this exactly once with it, so it's taken back once.
        let sender = unsafe { Box::from_raw(context as *mut Sender) };
        let _ = sender.send(value);
    }
    extern "C" fn clicked(id: *const c_char) {
        // SAFETY: notifications.m passes the notification's id as a NUL-terminated string that
        // stays valid until this returns, and nothing here keeps it.
        let id = unsafe { CStr::from_ptr(id) };
        super::clicked(&id.to_string_lossy());
    }
    pub fn init() -> bool {
        // SAFETY: `clicked` is a function, there for as long as notifications.m keeps it.
        unsafe { sensor_notifications_init(clicked) }
    }
    /// Whether notifications may be shown, asking the user first if `request`.
    pub async fn allowed(request: bool) -> bool {
        let (tx, rx) = tokio::sync::oneshot::channel::<i32>();
        // SAFETY: the boxed sender is passed back to `result` exactly once, which frees it.
        unsafe {
            sensor_notifications_permission(
                request,
                Box::into_raw(Box::new(tx)) as *mut c_void,
                result,
            )
        };
        rx.await.is_ok_and(|status| status >= AUTHORIZED)
    }
    pub async fn send(id: &str, title: &str, body: &str, sound: bool) -> Result<(), String> {
        let (id, title, body) = (
            CString::new(id).map_err(|e| e.to_string())?,
            CString::new(title.replace('\0', "")).map_err(|e| e.to_string())?,
            CString::new(body.replace('\0', "")).map_err(|e| e.to_string())?,
        );
        let (tx, rx) = tokio::sync::oneshot::channel::<i32>();
        // SAFETY: the strings are NUL-terminated and outlive the call, and notifications.m copies
        // them; the boxed sender is passed back to `result` exactly once, which frees it.
        unsafe {
            sensor_notifications_send(
                id.as_ptr(),
                title.as_ptr(),
                body.as_ptr(),
                sound,
                Box::into_raw(Box::new(tx)) as *mut c_void,
                result,
            )
        };
        if rx.await.map_err(|e| e.to_string())? == 0 {
            Ok(())
        } else {
            Err("macOS could not show the notification.".into())
        }
    }
}

#[cfg(target_os = "linux")]
mod native {
    use std::collections::{BTreeMap, HashMap};
    use std::future::poll_fn;
    use std::pin::Pin;
    use std::sync::Mutex;
    use zbus::export::futures_core::Stream;
    use zbus::zvariant::{DynamicType, Value};
    use zbus::{Connection, MatchRule, Message, MessageStream};

    use crate::lock;

    const SERVICE: &str = "org.freedesktop.Notifications";
    const PATH: &str = "/org/freedesktop/Notifications";
    /// One connection for as long as the app runs: some servers report a click only to the
    /// connection that sent the notification.
    static BUS: tokio::sync::OnceCell<Connection> = tokio::sync::OnceCell::const_new();
    /// Each notification still on screen, by the id the service gave it, to know which finding a
    /// click is for.
    static SHOWN: Mutex<BTreeMap<u32, String>> = Mutex::new(BTreeMap::new());
    /// Whether the service renders markup in a body. Asked once: it's the same for every
    /// notification.
    static MARKUP: tokio::sync::OnceCell<bool> = tokio::sync::OnceCell::const_new();

    pub fn init() -> bool {
        true
    }
    /// Allowed whenever the desktop's notification service answers; it has nothing to ask.
    pub async fn allowed(_: bool) -> bool {
        match bus().await {
            Ok(bus) => call(bus, "GetServerInformation", &()).await.is_ok(),
            Err(_) => false,
        }
    }
    pub async fn send(id: &str, title: &str, body: &str, sound: bool) -> Result<(), String> {
        show(id, title, body, sound)
            .await
            .map_err(|e| e.to_string())
    }

    async fn show(id: &str, title: &str, body: &str, sound: bool) -> zbus::Result<()> {
        let bus = bus().await?;
        // The body is plain text: a server that renders markup would read `<b>` as bold.
        let body = if renders_markup(bus).await? {
            body.replace('&', "&amp;")
                .replace('<', "&lt;")
                .replace('>', "&gt;")
        } else {
            body.to_owned()
        };
        let hints = HashMap::from([if sound {
            ("sound-name", Value::from("message-new-instant"))
        } else {
            ("suppress-sound", Value::from(true))
        }]);
        let actions = ["default", "Open"];
        let shown: u32 = call(
            bus,
            "Notify",
            &(
                "Open Bot Police",
                0_u32,
                "",
                title,
                body,
                actions.as_slice(),
                hints,
                -1_i32,
            ),
        )
        .await?
        .body()
        .deserialize()?;
        lock(&SHOWN).insert(shown, id.to_owned());
        Ok(())
    }

    async fn renders_markup(bus: &Connection) -> zbus::Result<bool> {
        MARKUP
            .get_or_try_init(|| async {
                let capabilities: Vec<String> = call(bus, "GetCapabilities", &())
                    .await?
                    .body()
                    .deserialize()?;
                Ok::<_, zbus::Error>(capabilities.iter().any(|c| c == "body-markup"))
            })
            .await
            .copied()
    }

    async fn call<B>(bus: &Connection, method: &str, body: &B) -> zbus::Result<Message>
    where
        B: serde::Serialize + DynamicType,
    {
        bus.call_method(Some(SERVICE), PATH, Some(SERVICE), method, body)
            .await
    }

    async fn bus() -> zbus::Result<&'static Connection> {
        BUS.get_or_try_init(|| async {
            let bus = Connection::session().await?;
            let rule = MatchRule::builder()
                .msg_type(zbus::message::Type::Signal)
                .interface(SERVICE)?
                .build();
            let signals = MessageStream::for_match_rule(rule, &bus, None).await?;
            tauri::async_runtime::spawn(listen(signals));
            Ok::<_, zbus::Error>(bus)
        })
        .await
    }

    async fn listen(mut signals: MessageStream) {
        // `poll_fn` here is `StreamExt::next`, which needs the futures crate: zbus exports only
        // the `Stream` trait.
        while let Some(signal) = poll_fn(|cx| Pin::new(&mut signals).poll_next(cx)).await {
            let Ok(signal) = signal else { continue };
            let header = signal.header();
            match header.member().map(|name| name.as_str()) {
                Some("ActionInvoked") => {
                    let Ok((id, action)) = signal.body().deserialize::<(u32, String)>() else {
                        continue;
                    };
                    let finding = lock(&SHOWN).get(&id).cloned();
                    if let (Some(finding), "default") = (finding, action.as_str()) {
                        super::clicked(&finding);
                    }
                }
                Some("NotificationClosed") => {
                    if let Ok((id, _)) = signal.body().deserialize::<(u32, u32)>() {
                        lock(&SHOWN).remove(&id);
                    }
                }
                _ => {}
            }
        }
    }
}

/// A click on a notification: bring the window forward and open its finding.
fn clicked(id: &str) {
    if let Some(app) = APP.get() {
        crate::show_window(app);
        let _ = app.emit("notification-open", id);
    }
}

#[derive(Deserialize)]
struct Pending {
    cursor: String,
    sound: bool,
    items: Vec<Notice>,
}
#[derive(Deserialize)]
struct Notice {
    id: String,
    title: String,
    body: String,
}

pub fn start(app: &tauri::AppHandle, engine: Engine) {
    let _ = APP.set(app.clone());
    // Only an app bundle has a notification center on macOS: not under `tauri dev`.
    if !native::init() {
        return;
    }
    tauri::async_runtime::spawn(async move {
        let mut cursor: Option<String> = None;
        let mut asked = false;
        loop {
            // After the first, each request waits for something new.
            let query = match &cursor {
                Some(after) => vec![("after", after.clone()), ("wait", WAIT_SECONDS.to_string())],
                None => vec![],
            };
            let Ok(pending) = engine
                .get_json::<Pending>("/api/notifications/pending", &query, HELD)
                .await
            else {
                // The engine may still be starting.
                tokio::time::sleep(RETRY).await;
                continue;
            };
            cursor = Some(pending.cursor);
            if pending.items.is_empty() {
                continue;
            }
            // macOS asks once, when the first notification is due.
            let allowed = native::allowed(!asked).await;
            asked = true;
            if !allowed {
                continue;
            }
            for notice in pending.items {
                if let Err(error) =
                    native::send(&notice.id, &notice.title, &notice.body, pending.sound).await
                {
                    eprintln!("[notifications] {error}");
                }
            }
        }
    });
}
