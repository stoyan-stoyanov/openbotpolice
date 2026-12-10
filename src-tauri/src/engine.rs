//! The engine: Sensor's Python process, which watches the sessions and reviews them. The shell
//! starts it on a free port with a new token, keeps the last of what it says on stderr to tell
//! the interface why it stopped, and stops it on quit. `Engine` is how the rest of the shell asks
//! it things.

use std::collections::VecDeque;
use std::error::Error;
use std::net::TcpListener;
use std::path::PathBuf;
use std::sync::{Arc, Mutex, OnceLock};
use std::time::{Duration, Instant};

use serde::de::DeserializeOwned;
use serde::Serialize;
use tauri::async_runtime::Receiver;
use tauri::{AppHandle, Manager, State};
use tauri_plugin_shell::process::{CommandChild, CommandEvent};
use tauri_plugin_shell::ShellExt;
use uuid::Uuid;

use crate::lock;

/// How long the engine may hold a request while nothing changes (`wait=` in the query).
pub const WAIT_SECONDS: u64 = 25;
/// The time limit for a request the engine may hold for `WAIT_SECONDS`.
pub const HELD: Duration = Duration::from_secs(WAIT_SECONDS + 15);
/// The time limit for one it answers at once.
pub const QUICK: Duration = Duration::from_secs(5);
/// After a failed request, before the next: the engine may be starting, or stopping.
pub const RETRY: Duration = Duration::from_secs(3);

/// How long the engine gets to stop on quit before it's killed.
const QUIT_GRACE: Duration = Duration::from_secs(5);
/// How often the quit looks whether the engine has stopped.
const EXIT_POLL: Duration = Duration::from_millis(50);
/// The lines of stderr kept to say why the engine stopped: a Python traceback ends with the line
/// that names the problem.
const STDERR_TAIL: usize = 5;

/// Where the engine listens, and the token it wants with every request. `backend_info` gives the
/// interface the same.
#[derive(Clone, Serialize)]
pub struct Engine {
    pub base_url: String,
    pub token: String,
}

impl Engine {
    /// A GET from the engine's API, read as JSON.
    pub async fn get_json<T: DeserializeOwned>(
        &self,
        path: &str,
        query: &[(&str, String)],
        timeout: Duration,
    ) -> Result<T, String> {
        client()?
            .get(self.url(path, query)?)
            .bearer_auth(&self.token)
            .timeout(timeout)
            .send()
            .await
            .and_then(|response| response.error_for_status())
            .map_err(|e| e.to_string())?
            .json()
            .await
            .map_err(|e| e.to_string())
    }

    /// A PUT of JSON to the engine's API, which it answers at once.
    pub async fn put_json<B: Serialize>(&self, path: &str, body: &B) -> Result<(), String> {
        client()?
            .put(self.url(path, &[])?)
            .bearer_auth(&self.token)
            .json(body)
            .timeout(QUICK)
            .send()
            .await
            .and_then(|response| response.error_for_status())
            .map_err(|e| e.to_string())?;
        Ok(())
    }

    fn url(&self, path: &str, query: &[(&str, String)]) -> Result<reqwest::Url, String> {
        let url = format!("{}{path}", self.base_url);
        // With no pairs, `parse_with_params` would still end the address with `?`.
        if query.is_empty() {
            reqwest::Url::parse(&url)
        } else {
            reqwest::Url::parse_with_params(&url, query)
        }
        .map_err(|e| e.to_string())
    }
}

/// The one HTTP client for the engine: never through a proxy, which would see the token, and
/// never following a redirect elsewhere.
fn client() -> Result<&'static reqwest::Client, String> {
    static CLIENT: OnceLock<Option<reqwest::Client>> = OnceLock::new();
    CLIENT
        .get_or_init(|| {
            reqwest::Client::builder()
                .no_proxy()
                .redirect(reqwest::redirect::Policy::none())
                .build()
                .ok()
        })
        .as_ref()
        .ok_or_else(|| "no HTTP client for the engine".to_string())
}

/// Whether the engine is still running; if it isn't, how it ended and the last it said.
#[derive(Clone, Serialize, Default)]
pub struct Status {
    exited: Option<String>,
}

/// The running engine, in the app's state from launch to quit.
pub struct Process {
    engine: Engine,
    child: Mutex<Option<CommandChild>>,
    status: Arc<Mutex<Status>>,
}

impl Process {
    pub fn engine(&self) -> &Engine {
        &self.engine
    }

    /// Ask the engine to stop, and kill it if it hasn't within `QUIT_GRACE`.
    pub fn stop(&self) {
        let Some(child) = lock(&self.child).take() else {
            return;
        };
        stop_gracefully(
            child.pid(),
            QUIT_GRACE,
            || lock(&self.status).exited.is_some(),
            || {
                let _ = child.kill();
            },
        );
    }
}

#[tauri::command]
pub fn backend_info(state: State<'_, Process>) -> Engine {
    state.engine.clone()
}

#[tauri::command]
pub fn backend_status(state: State<'_, Process>) -> Status {
    lock(&state.status).clone()
}

/// Start the engine on a free port with a new token.
pub fn start(app: &AppHandle) -> Result<Process, Box<dyn Error>> {
    let port = available_port()?;
    // Two random UUIDs: 244 random bits, as 64 hex digits.
    let token = format!("{}{}", Uuid::new_v4().simple(), Uuid::new_v4().simple());
    // A development build can use another folder; a release build always uses the app's own.
    let data_dir = match std::env::var_os("SENSOR_DEV_DATA_DIR") {
        Some(folder) if cfg!(debug_assertions) => PathBuf::from(folder),
        _ => app.path().app_data_dir()?,
    };
    std::fs::create_dir_all(&data_dir)?;
    let backend = app
        .path()
        .resource_dir()?
        .join("backend")
        .join("sensor-backend");
    // A development build can review with a stand-in model, to check the app with no account.
    let fixture =
        cfg!(debug_assertions) && std::env::var("SENSOR_DEV_FIXTURE").as_deref() == Ok("1");
    let (events, child) = app
        .shell()
        .command(backend)
        .args(fixture.then_some("--fixture"))
        .args([
            "--host",
            "127.0.0.1",
            "--port",
            &port.to_string(),
            "--data-dir",
            &data_dir.to_string_lossy(),
            "--parent-pid",
            &std::process::id().to_string(),
        ])
        // In the environment, not the arguments, which every user of the computer can read.
        .env("SENSOR_TOKEN", &token)
        .spawn()?;

    let status = Arc::new(Mutex::new(Status::default()));
    tauri::async_runtime::spawn(watch(events, Arc::clone(&status)));
    Ok(Process {
        engine: Engine {
            base_url: format!("http://127.0.0.1:{port}"),
            token,
        },
        child: Mutex::new(Some(child)),
        status,
    })
}

/// Pass what the engine says on to the shell's own output, and when it ends, say how.
async fn watch(mut events: Receiver<CommandEvent>, status: Arc<Mutex<Status>>) {
    let mut recent: VecDeque<String> = VecDeque::with_capacity(STDERR_TAIL);
    while let Some(event) = events.recv().await {
        match event {
            CommandEvent::Stdout(bytes) => {
                println!(
                    "[sensor-backend] {}",
                    String::from_utf8_lossy(&bytes).trim_end()
                );
            }
            CommandEvent::Stderr(bytes) => {
                let line = String::from_utf8_lossy(&bytes).trim_end().to_string();
                eprintln!("[sensor-backend] {line}");
                if !line.trim().is_empty() {
                    if recent.len() == STDERR_TAIL {
                        recent.pop_front();
                    }
                    recent.push_back(line);
                }
            }
            CommandEvent::Terminated(payload) => {
                let how = match (payload.code, payload.signal) {
                    (Some(code), _) => format!("exit code {code}"),
                    (None, Some(signal)) => format!("signal {signal}"),
                    (None, None) => "no exit code".to_string(),
                };
                let tail = recent.iter().cloned().collect::<Vec<_>>().join("\n");
                lock(&status).exited = Some(if tail.is_empty() {
                    how
                } else {
                    format!("{how}\n{tail}")
                });
            }
            _ => {}
        }
    }
}

/// Ask a process to stop, and kill it only if it hasn't within `grace`.
fn stop_gracefully(pid: u32, grace: Duration, exited: impl Fn() -> bool, kill: impl FnOnce()) {
    // SAFETY: `kill` takes two integers and touches no memory; `pid` is the engine's, which this
    // app started.
    if unsafe { libc::kill(pid as libc::pid_t, libc::SIGTERM) } == 0 {
        let deadline = Instant::now() + grace;
        while Instant::now() < deadline {
            if exited() {
                return;
            }
            std::thread::sleep(EXIT_POLL);
        }
    }
    kill();
}

fn available_port() -> Result<u16, Box<dyn Error>> {
    let listener = TcpListener::bind(("127.0.0.1", 0))?;
    Ok(listener.local_addr()?.port())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_query_is_escaped_and_left_off_when_empty() {
        let engine = Engine {
            base_url: "http://127.0.0.1:8765".into(),
            token: String::new(),
        };
        let url = |query: &[(&str, String)]| engine.url("/api/status", query).unwrap();
        assert_eq!(url(&[]).as_str(), "http://127.0.0.1:8765/api/status");
        assert_eq!(
            url(&[("after", "a&b c".into()), ("wait", "25".into())]).as_str(),
            "http://127.0.0.1:8765/api/status?after=a%26b+c&wait=25"
        );
    }
}
