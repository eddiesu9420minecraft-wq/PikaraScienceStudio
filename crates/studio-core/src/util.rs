//! Small helpers shared by every module: process spawning without console windows,
//! timestamps, hashing, app-data paths.

use sha2::{Digest, Sha256};
use std::path::{Path, PathBuf};
use std::process::{Command, Output, Stdio};
use std::time::Duration;

pub const CREATE_NO_WINDOW: u32 = crate::platform::CREATE_NO_WINDOW;

pub fn now_iso() -> String {
    chrono::Utc::now().format("%Y-%m-%dT%H:%M:%S%.3fZ").to_string()
}

pub fn now_ms() -> i64 {
    chrono::Utc::now().timestamp_millis()
}

pub fn sha256_hex(bytes: &[u8]) -> String {
    let mut h = Sha256::new();
    h.update(bytes);
    h.finalize().iter().map(|b| format!("{:02x}", b)).collect()
}

/// Windows `%APPDATA%\PikaraScienceStudio`, macOS `~/Library/Application Support/PikaraScienceStudio`,
/// Linux `$XDG_DATA_HOME/PikaraScienceStudio` (overridable with PIKARA_STUDIO_DATA for tests).
pub fn data_dir() -> PathBuf {
    if let Ok(p) = std::env::var("PIKARA_STUDIO_DATA") {
        return PathBuf::from(p);
    }
    crate::platform::data_base().join("PikaraScienceStudio")
}

/// Where tests create their sandboxes: `PIKARA_TEST_TMP` (an isolated folder chosen by whoever runs the tests) or the
/// system temp folder. Tests never write anywhere else.
pub fn test_tmp() -> PathBuf {
    match std::env::var("PIKARA_TEST_TMP") {
        Ok(p) if !p.is_empty() => PathBuf::from(p),
        _ => std::env::temp_dir(),
    }
}

/// Machine-local cache (downloaded runtimes, browser copies): `%LOCALAPPDATA%` / `~/Library/Caches` / `$XDG_CACHE_HOME`.
pub fn cache_dir() -> PathBuf {
    if let Ok(p) = std::env::var("PIKARA_STUDIO_DATA") {
        return PathBuf::from(p).join("cache");
    }
    crate::platform::cache_base().join("PikaraScienceStudio")
}

/// Exclusive per-data-dir lock for the process that runs the scheduler and the autopilot. Two processes driving the
/// same database would each start every queued job (duplicate renders, duplicate Claude runs). The returned file
/// handle must be kept alive; the OS releases the lock when the process exits (also on crash).
pub fn scheduler_lock() -> Result<std::fs::File, String> {
    let dir = data_dir();
    std::fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    let p = dir.join("scheduler.lock");
    crate::platform::open_exclusive(&p).map_err(|_| {
        format!("另一個 Pikara Science Studio（視窗或 --cli run-queue／auto-run）正在使用同一個資料夾執行佇列：{}。同一時間只能有一個程式執行佇列，請先關閉另一個。", clean_path(&dir))
    })
}

pub fn logs_dir() -> PathBuf {
    data_dir().join("logs")
}

/// Build a Command that never pops a console window.
pub fn cmd(program: &str) -> Command {
    let mut c = Command::new(program);
    crate::platform::process::configure(&mut c);
    c.stdin(Stdio::null());
    c
}

pub struct RunOut {
    pub code: i32,
    pub stdout: String,
    pub stderr: String,
}

impl RunOut {
    pub fn ok(&self) -> bool {
        self.code == 0
    }
    pub fn combined(&self) -> String {
        let mut s = self.stdout.clone();
        if !self.stderr.trim().is_empty() {
            if !s.is_empty() && !s.ends_with('\n') {
                s.push('\n');
            }
            s.push_str(&self.stderr);
        }
        s
    }
}

fn to_runout(o: Output) -> RunOut {
    RunOut {
        code: o.status.code().unwrap_or(-1),
        stdout: String::from_utf8_lossy(&o.stdout).into_owned(),
        stderr: String::from_utf8_lossy(&o.stderr).into_owned(),
    }
}

/// Run a program to completion with a timeout. Returns Err if it can't be started.
pub fn run(program: &str, args: &[&str], cwd: Option<&Path>, timeout: Duration) -> Result<RunOut, String> {
    run_env(program, args, cwd, &[], timeout)
}

pub fn run_env(
    program: &str,
    args: &[&str],
    cwd: Option<&Path>,
    env: &[(&str, &str)],
    timeout: Duration,
) -> Result<RunOut, String> {
    run_env_rm(program, args, cwd, env, &[], timeout)
}

/// Like run_env, and removes `env_remove` variables from the child only (never touches this process's environment).
pub fn run_env_rm(
    program: &str,
    args: &[&str],
    cwd: Option<&Path>,
    env: &[(&str, &str)],
    env_remove: &[&str],
    timeout: Duration,
) -> Result<RunOut, String> {
    let mut c = cmd(program);
    c.args(args).stdout(Stdio::piped()).stderr(Stdio::piped());
    c.env("PYTHONIOENCODING", "utf-8");
    for (k, v) in env {
        c.env(k, v);
    }
    for k in env_remove {
        c.env_remove(k);
    }
    if let Some(d) = cwd {
        c.current_dir(d);
    }
    let child = c.spawn().map_err(|e| format!("cannot start {program}: {e}"))?;
    let pid = child.id();
    let (tx, rx) = std::sync::mpsc::channel();
    std::thread::spawn(move || {
        let _ = tx.send(child.wait_with_output());
    });
    match rx.recv_timeout(timeout) {
        Ok(Ok(o)) => Ok(to_runout(o)),
        Ok(Err(e)) => Err(format!("{program}: {e}")),
        Err(_) => {
            kill_tree(pid);
            Err(format!("{program} timed out after {}s", timeout.as_secs()))
        }
    }
}

/// Kill a whole process tree (render.mjs → node → chrome-headless-shell, python → python); see platform::process.
pub fn kill_tree(pid: u32) -> String {
    crate::platform::process::kill_tree(pid)
}

fn run_raw(program: &str, args: &[&str]) -> Result<RunOut, String> {
    let mut c = cmd(program);
    c.args(args).stdout(Stdio::piped()).stderr(Stdio::piped());
    c.output().map(to_runout).map_err(|e| e.to_string())
}

/// Locate an executable on PATH (where.exe on Windows, as since v0.1; in-process PATH search elsewhere).
pub fn which(name: &str) -> Option<String> {
    if !cfg!(windows) {
        return crate::platform::which(name);
    }
    let o = run_raw("where.exe", &[name]).ok()?;
    if !o.ok() {
        return None;
    }
    o.stdout.lines().map(|l| l.trim()).find(|l| !l.is_empty()).map(|s| s.to_string())
}

/// TEST ONLY: `PIKARA_STUDIO_TEST_HIDE_TOOLS=ffprobe,ffmpeg` makes Studio behave as if these tools were not
/// installed (tool() returns None and job PATHs drop every folder that contains them). Used by the robustness
/// tests instead of uninstalling ffmpeg; never set in normal use.
pub fn hidden_tools() -> Vec<String> {
    std::env::var("PIKARA_STUDIO_TEST_HIDE_TOOLS")
        .unwrap_or_default()
        .split(',')
        .map(|s| s.trim().to_ascii_lowercase())
        .filter(|s| !s.is_empty())
        .collect()
}

/// PATH with the configured Node directory in front (pipeline scripts call `node`, `npx`).
pub fn path_with(dirs: &[&str]) -> String {
    let cur = std::env::var("PATH").unwrap_or_default();
    let hidden = hidden_tools();
    let keep = |d: &str| !hidden.iter().any(|t| Path::new(d).join(crate::platform::exe(t)).exists());
    let mut parts: Vec<String> = dirs.iter().filter(|d| !d.is_empty() && keep(d)).map(|d| d.to_string()).collect();
    parts.extend(crate::platform::split_path_list(&cur).into_iter().filter(|d| keep(d)));
    // macOS GUI apps start with PATH=/usr/bin:/bin:/usr/sbin:/sbin — add the standard Homebrew prefixes at the end
    for extra in extra_tool_dirs() {
        if !parts.contains(&extra) && keep(&extra) {
            parts.push(extra);
        }
    }
    crate::platform::join_path_list(parts)
}

/// Is `child` inside `root` (after canonicalisation)?
pub fn is_inside(root: &Path, child: &Path) -> bool {
    let r = std::fs::canonicalize(root).unwrap_or_else(|_| root.to_path_buf());
    let c = std::fs::canonicalize(child).unwrap_or_else(|_| child.to_path_buf());
    c.starts_with(&r)
}

/// Strip the \\?\ prefix canonicalize() adds on Windows.
pub fn clean_path(p: &Path) -> String {
    crate::platform::clean_path(p)
}

pub fn atomic_write(path: &Path, bytes: &[u8]) -> Result<(), String> {
    let dir = path.parent().ok_or("no parent dir")?;
    let tmp = dir.join(format!(
        ".{}.studio-tmp-{}",
        path.file_name().map(|s| s.to_string_lossy().to_string()).unwrap_or_default(),
        std::process::id()
    ));
    std::fs::write(&tmp, bytes).map_err(|e| format!("write {}: {e}", tmp.display()))?;
    // std::fs::rename uses MoveFileExW(MOVEFILE_REPLACE_EXISTING) on Windows → atomic replace on NTFS.
    std::fs::rename(&tmp, path).map_err(|e| {
        let _ = std::fs::remove_file(&tmp);
        format!("rename into {}: {e}", path.display())
    })
}

/// Tool folders that are not on a GUI app's PATH: macOS Homebrew (Apple Silicon and Intel prefixes), MacPorts.
/// Studio-managed runtimes are added separately (runtime module). Empty on Windows.
pub fn extra_tool_dirs() -> Vec<String> {
    if cfg!(target_os = "macos") {
        ["/opt/homebrew/bin", "/usr/local/bin", "/opt/local/bin"].iter().filter(|d| Path::new(d).is_dir()).map(|d| d.to_string()).collect()
    } else if cfg!(unix) {
        ["/usr/local/bin"].iter().filter(|d| Path::new(d).is_dir()).map(|d| d.to_string()).collect()
    } else {
        vec![]
    }
}

pub fn tail_lines(text: &str, n: usize) -> String {
    let lines: Vec<&str> = text.lines().collect();
    let start = lines.len().saturating_sub(n);
    lines[start..].join("\n")
}

/// Absolute path of an external tool (ffmpeg, ffprobe…). `Command::new("ffmpeg")` alone fails for WinGet
/// installs on some PATH layouts, so resolve via where.exe, then the WinGet Links / Packages folders. Cached.
pub fn tool(name: &str) -> Option<String> {
    if hidden_tools().iter().any(|t| t == &name.to_ascii_lowercase()) {
        return None;
    }
    static CACHE: once_cell::sync::Lazy<std::sync::Mutex<std::collections::HashMap<String, String>>> =
        once_cell::sync::Lazy::new(|| std::sync::Mutex::new(std::collections::HashMap::new()));
    if let Some(p) = CACHE.lock().unwrap_or_else(|e| e.into_inner()).get(name) {
        return Some(p.clone());
    }
    let exe = crate::platform::exe(name);
    let found = which(name).filter(|p| Path::new(p).exists()).or_else(|| {
        extra_tool_dirs().into_iter().map(|d| Path::new(&d).join(&exe)).find(|p| p.is_file()).map(|p| p.to_string_lossy().into_owned())
    }).or_else(|| {
        if !cfg!(windows) {
            return None;
        }
        let la = std::env::var("LOCALAPPDATA").ok()?;
        let links = Path::new(&la).join(r"Microsoft\WinGet\Links").join(&exe);
        if links.exists() {
            return Some(links.to_string_lossy().into());
        }
        let pk = Path::new(&la).join(r"Microsoft\WinGet\Packages");
        for e in std::fs::read_dir(&pk).ok()?.flatten() {
            if !e.file_name().to_string_lossy().to_ascii_lowercase().contains("ffmpeg") {
                continue;
            }
            for sub in std::fs::read_dir(e.path()).ok()?.flatten() {
                let c = sub.path().join("bin").join(&exe);
                if c.exists() {
                    return Some(c.to_string_lossy().into());
                }
            }
        }
        None
    })?;
    CACHE.lock().unwrap_or_else(|e| e.into_inner()).insert(name.to_string(), found.clone());
    Some(found)
}
