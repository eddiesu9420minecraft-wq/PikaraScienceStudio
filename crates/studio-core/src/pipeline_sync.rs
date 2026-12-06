//! Keep a project's pipeline (scripts, 3D engine sources, generators, docs, asset indexes and the large binary assets)
//! in step with the Studio build that runs it. "A new program must never run old scripts or old assets."
//!
//! Studio runs every job with the *project's* copy of the pipeline, but an installed Studio is a single exe: nothing
//! used to copy newer files into existing projects (v0.3.4 fixed that for `scripts/`). v0.4 extends it:
//!
//! | class | what | where it comes from | git |
//! |---|---|---|---|
//! | text  | `scripts/*`, `src/engine3d/**`, `src/diagnostics/**`, `assets3d/**`, `assets_audio/**`, `docs/**`, `public/assets/models/manifest.json`, `public/assets/library/library.json` | embedded in the exe (`FILES`, build.rs) | committed: one commit per sync, `git revert` undoes it |
//! | asset | `public/assets/models/**` (GLB, thumbnails), `public/assets/hdri/**`, `public/assets/library/{music,sfx,ambience}/**` | asset pack (`assetpack.rs`), copied by SHA-256 | **not** committed: the exact paths are listed in `.git/info/exclude`. Only when the project already tracks a path is it updated in place and included in the same commit |
//! | none  | everything else — in particular `public/assets/library/user/**` and `library.user.json` (the user's own music) | — | untouched |
//!
//! Why assets stay out of git: they are reproducible from the Studio build (the exe pins every file's hash), a few
//! hundred MB of history per update would be paid by every project, and a production worktree gets them from the
//! pack again in seconds. Only the *managed* paths are excluded, never the folders: a model the user or the AI adds
//! (`public/assets/models/my_part.glb` + its manifest entry) is an ordinary untracked file that git sees and that a
//! production's checkpoint commits and merges.
//!
//! Per file (text and asset alike):
//! - missing → added;
//! - equal to what Studio wrote last time (`.studio/pipeline.json`) → updated;
//! - no record (project from before this module): updated only if git tracks the file and it has no uncommitted
//!   changes, so the old version stays in git history (plus a copy in `.studio/pipeline-backup/<time>/`);
//! - changed by the user (differs from Studio's record, or uncommitted) → kept and reported (`--force` overwrites,
//!   with backup).
//!
//! `src/Root.tsx` is the project's own file (old projects have other versions of it): it is never replaced. The
//! diagnostic compositions the engine check needs (`Engine3DProbe`, `ModelViewer`) are *added* to it — one import
//! line and one `<Composition>` line each, taken from this build's template — and only when they are missing.
//!
//! Safety (see `safefs.rs` and the journal section below): every write is an atomic replacement (temp file, flush,
//! rename — the destination is never deleted first); no path may leave the project and nothing is written through a
//! symlink or junction; unchanged content (same SHA-256) is never rewritten; a sync that was cut off is recovered by
//! the next one; every sync that replaces files keeps the old versions and can be rolled back; commits run the
//! project's git hooks.
//!
//! Line endings are ignored when comparing text (git `core.autocrlf` rewrites them on checkout); assets compare
//! byte for byte, with a size + mtime shortcut so a sync that has nothing to do does not re-hash 200 MB.

use crate::assetpack;
use crate::gitops::{git, git_commit};
use crate::util::{clean_path, now_iso};
use serde_json::{json, Map, Value};
use sha2::{Digest, Sha256};
use std::collections::HashSet;
use std::path::{Path, PathBuf};
use std::sync::Mutex;

include!("pipeline_rules.rs");
// FILES (text, embedded) and ASSETS (index only), written by build.rs
include!(concat!(env!("OUT_DIR"), "/pipeline_bundle.rs"));

/// This build's `src/Root.tsx` — only used as the source of the registration lines (never written to a project).
const ROOT_TSX: &str = include_str!("../../../pipeline/src/Root.tsx");

const MANIFEST: &str = ".studio/pipeline.json";
const EXCLUDE_BEGIN: &str = "# >>> Pikara Studio asset pack (managed; do not edit between the markers)";
const EXCLUDE_END: &str = "# <<< Pikara Studio asset pack";

/// Scripts the v0.4 pipeline cannot work without: a build that does not carry them is broken (test below).
pub const REQUIRED_SCRIPTS: &[&str] = &[
    "render.mjs", "stills.mjs", "lib.mjs", "build_timeline.py", "generate_voiceover_cosy.py", "make_cn.py", "mix_audio.py", "music.py",
    "qa_video.py", "gpu_lock.py", "director_plan.py", "verify_engine3d.mjs", "qa_cinematic.py",
];

fn sha(bytes: &[u8]) -> String {
    // CRLF → LF so a checkout with core.autocrlf compares equal to the embedded copy
    let mut h = Sha256::new();
    let mut start = 0;
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'\r' && bytes.get(i + 1) == Some(&b'\n') {
            h.update(&bytes[start..i]);
            start = i + 1;
        }
        i += 1;
    }
    h.update(&bytes[start..]);
    h.finalize().iter().map(|b| format!("{b:02x}")).collect()
}

/// Which part of the pipeline a managed path belongs to (for the version report).
pub fn group_of(rel: &str) -> &'static str {
    if rel.starts_with("scripts/") {
        "scripts"
    } else if rel.starts_with("src/") {
        "engine"
    } else if rel.starts_with("docs/") {
        "docs"
    } else if rel.starts_with("assets3d/") || rel.starts_with("assets_audio/") {
        "generators"
    } else if classify(rel) == Class::Asset {
        "assets"
    } else {
        "index"
    }
}

fn sha_of_group(group: Option<&str>) -> String {
    let mut h = Sha256::new();
    for (rel, bytes) in FILES {
        if group.is_none_or(|g| group_of(rel) == g) {
            h.update(rel.as_bytes());
            h.update([0u8]);
            h.update(sha(bytes).as_bytes());
        }
    }
    h.finalize().iter().take(8).map(|b| format!("{b:02x}")).collect()
}

/// Hash of all embedded text files (shown by `build-info` and recorded in the manifest).
pub fn bundle_sha() -> String {
    static S: std::sync::OnceLock<String> = std::sync::OnceLock::new();
    S.get_or_init(|| sha_of_group(None)).clone()
}

/// Versions of everything this build carries: scripts, engine sources, generators, docs, asset pack.
pub fn versions() -> Value {
    let count = |g: &str| FILES.iter().filter(|(r, _)| group_of(r) == g).count();
    let mut v = json!({"studioVersion": env!("CARGO_PKG_VERSION"), "bundle": bundle_sha(), "files": FILES.len()});
    for g in ["scripts", "engine", "generators", "docs", "index"] {
        v[g] = json!({"sha": sha_of_group(Some(g)), "files": count(g)});
    }
    v["assetPack"] = json!({"id": assetpack::expected_id(), "files": ASSETS.len(), "bytes": assetpack::expected_bytes()});
    v
}

#[derive(Debug, PartialEq, Eq, Clone, Copy)]
pub enum Action {
    Current,
    Add,
    Update,
    /// user's version kept
    KeepModified,
    KeepUncommitted,
}

impl Action {
    fn label(self) -> &'static str {
        match self {
            Action::Current => "current",
            Action::Add => "add",
            Action::Update => "update",
            Action::KeepModified => "keep-modified",
            Action::KeepUncommitted => "keep-uncommitted",
        }
    }
}

/// Pure decision for one file. `recorded` = hash Studio wrote last time; `tracked_clean` = git tracks the file and
/// it has no uncommitted changes.
pub fn decide(current: Option<&str>, want: &str, recorded: Option<&str>, tracked_clean: bool, force: bool) -> Action {
    match current {
        None => Action::Add,
        Some(c) if c == want => Action::Current,
        Some(_) if force => Action::Update,
        Some(c) => match recorded {
            Some(r) if r == c => Action::Update,
            Some(_) => Action::KeepModified,
            None if tracked_clean => Action::Update,
            None => Action::KeepUncommitted,
        },
    }
}

fn read_manifest_doc(root: &Path) -> Value {
    std::fs::read_to_string(root.join(MANIFEST)).ok().and_then(|s| serde_json::from_str::<Value>(&s).ok()).unwrap_or(Value::Null)
}

/// Is `dir` a pipeline project (Studio would run scripts from it)?
pub fn is_pipeline_project(dir: &Path) -> bool {
    dir.join("scripts").join("render.mjs").is_file() && dir.join("package.json").is_file()
}

/// Progress of a running sync (asset copies are the slow part).
#[derive(Debug, Clone)]
pub struct Progress<'a> {
    pub done: usize,
    pub total: usize,
    pub bytes_done: u64,
    pub bytes_total: u64,
    pub file: &'a str,
}

/// What a sync installs: text files (path, bytes) and the asset index (path, size, SHA-256). A build's own bundle is
/// `Bundle::embedded()`; unit tests pass a handful of small synthetic files instead of the real pipeline.
#[derive(Clone, Copy)]
pub struct Bundle<'a> {
    pub files: &'a [(&'a str, &'a [u8])],
    pub assets: &'a [(&'a str, u64, &'a str)],
}

impl Bundle<'static> {
    pub fn embedded() -> Self {
        Bundle { files: FILES, assets: ASSETS }
    }
}

impl Bundle<'_> {
    fn text_sha(&self) -> String {
        let mut h = Sha256::new();
        for (rel, bytes) in self.files {
            h.update(rel.as_bytes());
            h.update([0u8]);
            h.update(sha(bytes).as_bytes());
        }
        h.finalize().iter().take(8).map(|b| format!("{b:02x}")).collect()
    }

    fn asset_id(&self) -> String {
        assetpack::id_of(self.assets.iter().copied())
    }
}

pub struct Options<'a> {
    /// false = plan only (nothing is written)
    pub apply: bool,
    pub force: bool,
    pub commit: bool,
    /// false = text files only
    pub assets: bool,
    pub sources: Option<Vec<assetpack::Source>>,
    pub progress: Option<&'a dyn Fn(&Progress)>,
    /// None = this build's embedded bundle
    pub bundle: Option<Bundle<'a>>,
    /// true = hash every existing asset again instead of trusting the recorded size + modification time
    pub rehash: bool,
    /// Test hook: stop with an error after this many files were written (simulates a sync that is cut off).
    #[doc(hidden)]
    pub fail_after: Option<usize>,
}

impl Default for Options<'_> {
    fn default() -> Self {
        Options { apply: true, force: false, commit: true, assets: true, sources: None, progress: None, bundle: None, rehash: false, fail_after: None }
    }
}

/// One sync at a time per process (startup, the queue and a production may ask for the same folder together).
static LOCK: Mutex<()> = Mutex::new(());

/// Plan (apply = false) or apply the sync for one project folder (main project or production worktree).
/// `commit`: commit the changed files (only those paths) when the folder is a git repository.
pub fn sync(root: &Path, apply: bool, force: bool, commit: bool) -> Result<Value, String> {
    sync_with(root, Options { apply, force, commit, ..Default::default() })
}

fn mtime_ms(p: &Path) -> Option<i64> {
    let t = std::fs::metadata(p).and_then(|m| m.modified()).ok()?;
    t.duration_since(std::time::UNIX_EPOCH).ok().map(|d| d.as_millis() as i64)
}

// ------------------------------------------------------------------ journal, recovery, rollback
//
// Every sync that changes anything keeps a journal while it runs — `.studio/pipeline-sync.journal.jsonl`, one JSON
// line per step, appended and flushed:
//
//   {"start": "<stamp>", "studioVersion": …}
//   {"begin": "<path>", "kind": "add"|"update", "class": "text"|"asset"}     before a file is touched
//   {"done":  "<path>", "sha": "<hash written>"}                              after its atomic replacement
//   {"end": true, "commit": "<git hash or null>"}
//
// and puts what it replaces in `.studio/pipeline-backup/<stamp>/`: the previous version of every updated file (same
// relative path), and the previous `.studio/pipeline.json` as `pipeline.json.before`. When the sync finishes the
// journal moves into that folder (`journal.jsonl`).
//
// * Interrupted sync (crash, power cut, killed process): the journal is still at its working location, without an
//   "end" line. Because every replacement is atomic, each file is either the old or the new version — never broken.
//   The next sync removes the one temporary file that was being written (`<path>.studio-tmp`), archives the journal
//   as `journal.interrupted.jsonl`, and simply continues: files that already arrived compare equal by SHA-256 and are
//   skipped.
// * Rollback (`rollback`): undoes one sync from its backup folder — restores every updated file, removes the files
//   it added, and puts the previous manifest back. A file the user changed after the sync is left alone and
//   reported.

const JOURNAL: &str = ".studio/pipeline-sync.journal.jsonl";
const BACKUP_DIR: &str = ".studio/pipeline-backup";

struct Journal<'a> {
    root: &'a Path,
    stamp: &'a str,
    before: &'a Value,
    file: Option<std::fs::File>,
    writes: usize,
}

impl<'a> Journal<'a> {
    fn new(root: &'a Path, stamp: &'a str, before: &'a Value) -> Self {
        Journal { root, stamp, before, file: None, writes: 0 }
    }

    fn line(&mut self, v: Value) -> Result<(), String> {
        use std::io::Write;
        if self.file.is_none() {
            // first change of this sync: keep the previous manifest, then open the journal
            let keep = format!("{BACKUP_DIR}/{}/pipeline.json.before", self.stamp);
            let body = if self.before.is_null() { "null".to_string() } else { self.before.to_string() };
            crate::safefs::write_atomic(self.root, &keep, body.as_bytes())?;
            let p = crate::safefs::prepare_parent(self.root, JOURNAL)?;
            let mut f = std::fs::OpenOptions::new().create(true).append(true).open(&p).map_err(|e| format!("無法建立同步紀錄 {}：{e}", clean_path(&p)))?;
            writeln!(f, "{}", json!({"start": self.stamp, "studioVersion": env!("CARGO_PKG_VERSION"), "at": now_iso()})).map_err(|e| e.to_string())?;
            self.file = Some(f);
        }
        let f = self.file.as_mut().unwrap();
        writeln!(f, "{v}").and_then(|_| f.flush()).and_then(|_| f.sync_data()).map_err(|e| format!("無法寫入同步紀錄：{e}"))
    }

    fn begin(&mut self, rel: &str, kind: &str, class: &str) -> Result<(), String> {
        self.line(json!({"begin": rel, "kind": kind, "class": class}))
    }

    fn done(&mut self, rel: &str, sha: &str) -> Result<(), String> {
        self.writes += 1;
        self.line(json!({"done": rel, "sha": sha}))
    }

    fn backup_rel(&self, rel: &str) -> String {
        format!("{BACKUP_DIR}/{}/{rel}", self.stamp)
    }

    /// Close the journal and move it next to the backups. Nothing happens when the sync changed nothing.
    fn finish(mut self, commit: Option<&str>) -> Result<(), String> {
        if self.file.is_none() {
            return Ok(());
        }
        self.line(json!({"end": true, "commit": commit, "at": now_iso()}))?;
        self.file = None;
        archive_journal(self.root, self.stamp, "journal.jsonl")
    }
}

fn archive_journal(root: &Path, stamp: &str, name: &str) -> Result<(), String> {
    let from = crate::safefs::safe_path(root, JOURNAL)?;
    let to = crate::safefs::prepare_parent(root, &format!("{BACKUP_DIR}/{stamp}/{name}"))?;
    std::fs::rename(&from, &to).map_err(|e| format!("無法保存同步紀錄：{e}"))
}

fn read_journal(p: &Path) -> Vec<Value> {
    std::fs::read_to_string(p).unwrap_or_default().lines().filter_map(|l| serde_json::from_str::<Value>(l).ok()).collect()
}

/// (stamp, completed [(path, sha, kind, class)], begun-but-not-finished paths, has end line, commit)
type JournalSummary = (String, Vec<(String, String, String, String)>, Vec<String>, bool, Option<String>);

fn summarize_journal(lines: &[Value]) -> JournalSummary {
    let stamp = lines.iter().find_map(|l| l["start"].as_str()).unwrap_or("").to_string();
    let mut begun: Vec<(String, String, String)> = vec![];
    let mut done = vec![];
    let mut ended = false;
    let mut commit = None;
    for l in lines {
        if let Some(r) = l["begin"].as_str() {
            begun.push((r.to_string(), l["kind"].as_str().unwrap_or("update").to_string(), l["class"].as_str().unwrap_or("text").to_string()));
        } else if let Some(r) = l["done"].as_str() {
            if let Some(i) = begun.iter().position(|b| b.0 == r) {
                let b = begun.remove(i);
                done.push((b.0, l["sha"].as_str().unwrap_or("").to_string(), b.1, b.2));
            }
        } else if l["end"] == json!(true) {
            ended = true;
            commit = l["commit"].as_str().map(String::from);
        }
    }
    (stamp, done, begun.into_iter().map(|b| b.0).collect(), ended, commit)
}

/// Clean up after a sync that did not finish. Safe to call at any time; returns what it found, or None.
pub fn recover(root: &Path) -> Result<Option<Value>, String> {
    let p = crate::safefs::safe_path(root, JOURNAL)?;
    if !p.is_file() {
        return Ok(None);
    }
    let lines = read_journal(&p);
    let (stamp, done, in_flight, ended, _) = summarize_journal(&lines);
    let stamp = if stamp.is_empty() || crate::safefs::check_rel(&stamp).is_err() { format!("unknown-{}", now_iso().replace([':', '.'], "-")) } else { stamp };
    let mut removed = vec![];
    for rel in &in_flight {
        if crate::safefs::remove_tmp(root, rel)? {
            removed.push(format!("{rel}{}", crate::safefs::TMP_SUFFIX));
        }
    }
    archive_journal(root, &stamp, if ended { "journal.jsonl" } else { "journal.interrupted.jsonl" })?;
    if ended {
        return Ok(None);
    }
    Ok(Some(json!({
        "interrupted": stamp,
        "completed": done.iter().map(|d| d.0.clone()).collect::<Vec<_>>(),
        "inFlight": in_flight,
        "removedTemporaryFiles": removed,
        "backup": format!("{BACKUP_DIR}/{stamp}"),
    })))
}

fn current_hash(root: &Path, rel: &str, class: &str) -> Result<Option<String>, String> {
    let p = crate::safefs::safe_path(root, rel)?;
    if !p.is_file() {
        return Ok(None);
    }
    Ok(Some(if class == "asset" { assetpack::file_sha(&p)?.1 } else { sha(&std::fs::read(&p).map_err(|e| e.to_string())?) }))
}

fn restore_from_backup(root: &Path, backup_rel: &str, rel: &str) -> Result<(), String> {
    let from = crate::safefs::safe_path(root, backup_rel)?;
    let dest = crate::safefs::prepare_parent(root, rel)?;
    let tmp = crate::safefs::tmp_path(&dest);
    let res = std::fs::copy(&from, &tmp)
        .map_err(|e| format!("無法還原 {rel}：{e}"))
        .and_then(|_| std::fs::File::open(&tmp).and_then(|f| f.sync_all()).map_err(|e| e.to_string()))
        .and_then(|_| crate::safefs::replace(&tmp, &dest));
    if res.is_err() {
        let _ = std::fs::remove_file(&tmp);
    }
    res
}

/// The syncs that can be rolled back, newest first: [{stamp, files, interrupted, rolledBack, commit}].
pub fn backups(root: &Path) -> Vec<Value> {
    let Ok(dir) = crate::safefs::safe_path(root, BACKUP_DIR) else { return vec![] };
    let mut out = vec![];
    for e in std::fs::read_dir(&dir).into_iter().flatten().flatten() {
        let name = e.file_name().to_string_lossy().to_string();
        let (done, interrupted) = match (e.path().join("journal.jsonl"), e.path().join("journal.interrupted.jsonl")) {
            (j, _) if j.is_file() => (read_journal(&j), false),
            (_, j) if j.is_file() => (read_journal(&j), true),
            _ => continue,
        };
        let (_, ops, _, _, commit) = summarize_journal(&done);
        out.push(json!({"stamp": name, "files": ops.len(), "interrupted": interrupted, "rolledBack": e.path().join("rolled-back.json").is_file(), "commit": commit}));
    }
    out.sort_by(|a, b| b["stamp"].as_str().cmp(&a["stamp"].as_str()));
    out
}

/// Undo one sync (`stamp`; None = the newest one that was not rolled back yet) from its backup folder.
/// Files changed since that sync are left alone and listed in `skipped` (`force` restores them too).
/// Git history is not rewritten: when the sync made a commit its hash is returned so it can be reverted.
pub fn rollback(root: &Path, stamp: Option<&str>, force: bool) -> Result<Value, String> {
    let _guard = LOCK.lock().unwrap_or_else(|e| e.into_inner());
    recover(root)?;
    let list = backups(root);
    let stamp = match stamp {
        Some(s) => s.to_string(),
        None => list.iter().find(|b| b["rolledBack"] == json!(false)).and_then(|b| b["stamp"].as_str()).ok_or("沒有可以回滾的同步紀錄")?.to_string(),
    };
    crate::safefs::check_rel(&stamp)?;
    let base = format!("{BACKUP_DIR}/{stamp}");
    let dir = crate::safefs::safe_path(root, &base)?;
    if dir.join("rolled-back.json").is_file() {
        return Err(format!("{stamp} 這次同步已經回滾過了"));
    }
    let lines = [dir.join("journal.jsonl"), dir.join("journal.interrupted.jsonl")].iter().find(|p| p.is_file()).map(|p| read_journal(p)).ok_or_else(|| format!("找不到 {stamp} 的同步紀錄"))?;
    let (_, done, _, _, commit) = summarize_journal(&lines);
    let (mut restored, mut removed, mut skipped) = (vec![], vec![], vec![]);
    for (rel, written, kind, class) in done.iter().rev() {
        let now = current_hash(root, rel, class)?;
        // only undo what is still exactly what the sync wrote
        if !force && now.as_deref() != Some(written.as_str()) {
            skipped.push(json!({"file": rel, "reason": if now.is_none() { "檔案已不存在" } else { "同步之後被修改過" }}));
            continue;
        }
        if kind == "add" {
            let p = crate::safefs::safe_path(root, rel)?;
            if p.is_file() {
                std::fs::remove_file(&p).map_err(|e| format!("無法移除 {rel}：{e}"))?;
            }
            removed.push(rel.clone());
        } else {
            let bk = format!("{base}/{rel}");
            if !crate::safefs::safe_path(root, &bk)?.is_file() {
                skipped.push(json!({"file": rel, "reason": "沒有備份"}));
                continue;
            }
            restore_from_backup(root, &bk, rel)?;
            restored.push(rel.clone());
        }
    }
    // the manifest as it was before that sync
    let before = dir.join("pipeline.json.before");
    if let Ok(s) = std::fs::read_to_string(&before) {
        if s.trim() == "null" {
            let m = crate::safefs::safe_path(root, MANIFEST)?;
            if m.is_file() {
                std::fs::remove_file(&m).map_err(|e| e.to_string())?;
            }
        } else {
            crate::safefs::write_atomic(root, MANIFEST, s.as_bytes())?;
        }
    }
    let result = json!({"ok": true, "stamp": stamp, "restored": restored, "removed": removed, "skipped": skipped, "commit": commit,
                        "note": if commit.is_some() { "這次同步有一個 git commit；需要時用 git revert 還原它（Studio 不會改寫歷史）" } else { "" }});
    crate::safefs::write_atomic(root, &format!("{base}/rolled-back.json"), result.to_string().as_bytes())?;
    Ok(result)
}

struct GitInfo {
    is_repo: bool,
    tracked: HashSet<String>,
    dirty: HashSet<String>,
}

fn git_info(root: &Path) -> GitInfo {
    let is_repo = git(root, &["rev-parse", "--is-inside-work-tree"]).map(|o| o.ok()).unwrap_or(false);
    if !is_repo {
        return GitInfo { is_repo, tracked: HashSet::new(), dirty: HashSet::new() };
    }
    // one git call for all managed folders instead of one per file
    let mut spec: Vec<&str> = WALK_ROOTS.to_vec();
    spec.push("src/Root.tsx");
    let mut a = vec!["ls-files", "--"];
    a.extend(spec.iter().copied());
    let tracked = git(root, &a).map(|o| o.stdout.lines().map(|l| l.trim().to_string()).collect()).unwrap_or_default();
    let mut s = vec!["status", "--porcelain", "--untracked-files=no", "--"];
    s.extend(spec.iter().copied());
    let dirty = git(root, &s)
        .map(|o| o.stdout.lines().filter(|l| l.len() > 3).map(|l| l[3..].trim().trim_matches('"').to_string()).collect())
        .unwrap_or_default();
    GitInfo { is_repo, tracked, dirty }
}

/// The managed block of `.git/info/exclude`: exactly the pack's paths that git does not track.
fn write_exclude(root: &Path, paths: &[&str]) -> Result<(), String> {
    let o = git(root, &["rev-parse", "--git-path", "info/exclude"])?;
    if !o.ok() {
        return Ok(());
    }
    let rel = o.stdout.trim();
    let p = if Path::new(rel).is_absolute() { PathBuf::from(rel) } else { root.join(rel) };
    let cur = std::fs::read_to_string(&p).unwrap_or_default();
    let mut out = String::new();
    let mut skipping = false;
    for l in cur.lines() {
        if l.trim() == EXCLUDE_BEGIN {
            skipping = true;
        } else if l.trim() == EXCLUDE_END {
            skipping = false;
        } else if !skipping {
            out.push_str(l);
            out.push('\n');
        }
    }
    if !paths.is_empty() {
        out.push_str(EXCLUDE_BEGIN);
        out.push('\n');
        for r in paths {
            out.push('/');
            out.push_str(r);
            out.push('\n');
        }
        out.push_str(EXCLUDE_END);
        out.push('\n');
    }
    if out != cur {
        if let Some(d) = p.parent() {
            std::fs::create_dir_all(d).map_err(|e| e.to_string())?;
        }
        // git's own file (inside the git folder, which for a worktree is outside the project): never through a link
        if std::fs::symlink_metadata(&p).map(|m| crate::safefs::is_link(&m)).unwrap_or(false) {
            return Err(format!("拒絕寫入 {}：它是連結", clean_path(&p)));
        }
        crate::safefs::write_atomic_at(&p, out.as_bytes())?;
    }
    Ok(())
}

// ------------------------------------------------------------------ Root.tsx registration (additive)

/// (import line, composition id, composition line) for every diagnostics composition of this build's Root.tsx.
pub fn registrations() -> Vec<(String, String, String)> {
    registrations_from(ROOT_TSX)
}

fn registrations_from(template: &str) -> Vec<(String, String, String)> {
    let imp = regex::Regex::new(r#"^import\s*\{\s*(\w+)\s*\}\s*from\s*'\./diagnostics/(\w+)';?\s*$"#).unwrap();
    let id = regex::Regex::new(r#"id="([^"]+)""#).unwrap();
    let mut out = vec![];
    for l in template.lines() {
        let Some(c) = imp.captures(l.trim()) else { continue };
        let name = c[1].to_string();
        let comp = template.lines().find(|x| x.contains("<Composition") && x.contains(&format!("component={{{name}}}")));
        if let Some(cl) = comp {
            if let Some(i) = id.captures(cl) {
                out.push((l.trim().to_string(), i[1].to_string(), cl.trim().to_string()));
            }
        }
    }
    out
}

/// Add the missing diagnostics registrations to a Root.tsx text. Returns (new text, added ids) or the reason it
/// cannot be done automatically. Never removes or rewrites an existing line.
pub fn patch_root_tsx(cur: &str, regs: &[(String, String, String)], have_file: &dyn Fn(&str) -> bool) -> Result<(String, Vec<String>), String> {
    let nl = if cur.contains("\r\n") { "\r\n" } else { "\n" };
    let mut lines: Vec<String> = cur.lines().map(String::from).collect();
    let mut added = vec![];
    for (import, id, comp) in regs {
        let module = import.split('\'').nth(1).unwrap_or("").to_string();
        let name = module.rsplit('/').next().unwrap_or("").to_string();
        let has_import = lines.iter().any(|l| l.contains(&format!("'{module}'")) || l.contains(&format!("\"{module}\"")));
        let has_comp = lines.iter().any(|l| l.contains(&format!("id=\"{id}\"")) || l.contains(&format!("id='{id}'")));
        if (has_import && has_comp) || !have_file(&name) {
            continue;
        }
        if !has_comp {
            let folder = lines.iter().position(|l| l.contains("<Folder") && l.contains("Diagnostics"));
            match folder {
                Some(f) => {
                    let Some(close) = lines.iter().enumerate().skip(f).find(|(_, l)| l.contains("</Folder>")).map(|(i, _)| i) else {
                        return Err("src/Root.tsx 的 Diagnostics 資料夾沒有結尾標籤".into());
                    };
                    let indent: String = lines[close].chars().take_while(|c| c.is_whitespace()).collect();
                    lines.insert(close, format!("{indent}  {comp}"));
                }
                None => {
                    // no Diagnostics folder yet: add one before the root fragment closes
                    let Some(end) = lines.iter().rposition(|l| l.trim() == "</>") else {
                        return Err("src/Root.tsx 的結構與預期不同（找不到 Diagnostics 資料夾，也找不到最外層的 </>）".into());
                    };
                    let indent: String = lines[end].chars().take_while(|c| c.is_whitespace()).collect();
                    lines.insert(end, format!("{indent}  </Folder>"));
                    lines.insert(end, format!("{indent}    {comp}"));
                    lines.insert(end, format!("{indent}  <Folder name=\"Diagnostics\">"));
                }
            }
        }
        if !has_import {
            let at = lines.iter().rposition(|l| l.trim_start().starts_with("import ") && l.contains("./diagnostics/")).or_else(|| lines.iter().rposition(|l| l.trim_start().starts_with("import ")));
            let Some(at) = at else { return Err("src/Root.tsx 沒有任何 import，無法自動註冊診斷用的 composition".into()) };
            lines.insert(at + 1, import.clone());
        }
        added.push(id.clone());
    }
    let mut out = lines.join(nl);
    if cur.ends_with('\n') {
        out.push_str(nl);
    }
    Ok((out, added))
}

// ------------------------------------------------------------------ sync

pub fn sync_with(root: &Path, opt: Options) -> Result<Value, String> {
    if !is_pipeline_project(root) {
        return Ok(json!({"ok": true, "skipped": "not a pipeline project", "root": clean_path(root)}));
    }
    let _guard = LOCK.lock().unwrap_or_else(|e| e.into_inner());
    let (apply, force) = (opt.apply, opt.force);
    let (fail_after, progress, rehash, with_assets, do_commit) = (opt.fail_after, opt.progress, opt.rehash, opt.assets, opt.commit);
    let bundle: Bundle = match opt.bundle {
        Some(b) => b,
        None => Bundle { files: FILES, assets: ASSETS },
    };
    let embedded = opt.bundle.is_none();
    let bundle_id = if embedded { bundle_sha() } else { bundle.text_sha() };
    let pack_id = bundle.asset_id();
    // a sync that was cut off: remove its temporary file, keep its journal with the backups, then carry on
    let recovered = if apply { recover(root)? } else { None };
    let doc = read_manifest_doc(root);
    let manifest: Map<String, Value> = doc["files"].as_object().cloned().unwrap_or_default();
    let asset_rec: Map<String, Value> = doc["assets"].as_object().cloned().unwrap_or_default();
    let gi = git_info(root);
    if gi.is_repo && apply {
        // manifest, journal and backups live in .studio/ — never committed
        crate::claude::ensure_excluded(root)?;
    }
    let stamp = now_iso().replace([':', '.'], "-");
    let mut journal = Journal::new(root, &stamp, &doc);
    let mut files = vec![];
    let mut changed: Vec<String> = vec![];
    let mut kept: Vec<String> = vec![];
    let mut blocked: Vec<Value> = vec![];
    let mut skipped_same = 0usize;
    let mut to_commit: Vec<String> = vec![];
    let mut new_manifest = manifest.clone();
    let mut pending = json!({"scripts": 0, "engine": 0, "generators": 0, "docs": 0, "index": 0, "assets": 0});
    let bump = |p: &mut Value, g: &str| p[g] = json!(p[g].as_u64().unwrap_or(0) + 1);
    let cut_off = |j: &Journal| -> Result<(), String> {
        match fail_after {
            Some(n) if j.writes >= n => Err(format!("（測試）同步在寫入 {n} 個檔案後中斷")),
            _ => Ok(()),
        }
    };
    // text files an interrupted sync already wrote are still uncommitted: they belong in this sync's commit
    let carried: HashSet<String> = recovered.as_ref().and_then(|r| r["completed"].as_array()).map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect()).unwrap_or_default();

    // ---- text
    for (rel, bytes) in bundle.files {
        let want = sha(bytes);
        // the path must stay inside the project; a link in the way is reported and the file is left alone
        let path = match crate::safefs::safe_path(root, rel) {
            Ok(p) => p,
            Err(e) => {
                files.push(json!({"file": rel, "action": "blocked", "group": group_of(rel)}));
                blocked.push(json!({"file": rel, "reason": e}));
                continue;
            }
        };
        let current = std::fs::read(&path).ok().map(|b| sha(&b));
        let tracked_clean = gi.tracked.contains(*rel) && !gi.dirty.contains(*rel);
        let act = decide(current.as_deref(), &want, manifest.get(*rel).and_then(|v| v.as_str()), tracked_clean, force);
        files.push(json!({"file": rel, "action": act.label(), "group": group_of(rel)}));
        match act {
            Action::Current => {
                skipped_same += 1;
                new_manifest.insert(rel.to_string(), json!(want));
                if carried.contains(*rel) {
                    to_commit.push(rel.to_string());
                }
            }
            Action::Add | Action::Update => {
                if apply {
                    journal.begin(rel, if act == Action::Update { "update" } else { "add" }, "text")?;
                    if act == Action::Update {
                        crate::safefs::backup(root, rel, &journal.backup_rel(rel))?;
                    }
                    crate::safefs::write_atomic(root, rel, bytes)?;
                    journal.done(rel, &want)?;
                    new_manifest.insert(rel.to_string(), json!(want));
                    cut_off(&journal)?;
                } else {
                    bump(&mut pending, group_of(rel));
                }
                changed.push(rel.to_string());
                to_commit.push(rel.to_string());
            }
            Action::KeepModified | Action::KeepUncommitted => kept.push(rel.to_string()),
        }
    }

    // ---- assets (by SHA-256, from the pack): unchanged content is never copied again
    let mut unavailable: Vec<String> = vec![];
    let mut new_assets = asset_rec.clone();
    let mut bytes_copied = 0u64;
    let mut source_problems: Vec<String> = vec![];
    let mut source_names: Vec<String> = vec![];
    if with_assets {
        let (srcs, problems) = match opt.sources {
            Some(s) => (s, vec![]),
            None => assetpack::sources(),
        };
        source_problems = problems;
        source_names = srcs.iter().map(|s| s.describe()).collect();
        // decide first (cheap), then copy with progress
        let mut todo: Vec<(&str, u64, &str, Action)> = vec![];
        for (rel, size, want) in bundle.assets {
            let path = match crate::safefs::safe_path(root, rel) {
                Ok(p) => p,
                Err(e) => {
                    files.push(json!({"file": rel, "action": "blocked", "group": "assets", "bytes": size}));
                    blocked.push(json!({"file": rel, "reason": e}));
                    continue;
                }
            };
            let meta = std::fs::metadata(&path).ok().filter(|m| m.is_file());
            let rec = asset_rec.get(*rel);
            let rec_sha = rec.and_then(|r| r["sha"].as_str());
            let current: Option<String> = match &meta {
                None => None,
                Some(m) => {
                    // unchanged since Studio last hashed it (size + mtime) → the recorded SHA-256 still describes it
                    let same = !rehash && rec.is_some_and(|r| r["size"].as_u64() == Some(m.len()) && r["mtime"].as_i64() == mtime_ms(&path) && r["cur"].is_string());
                    if same {
                        rec.and_then(|r| r["cur"].as_str()).map(String::from)
                    } else {
                        Some(assetpack::file_sha(&path)?.1)
                    }
                }
            };
            let tracked_clean = gi.tracked.contains(*rel) && !gi.dirty.contains(*rel);
            let act = decide(current.as_deref(), want, rec_sha, tracked_clean, force);
            files.push(json!({"file": rel, "action": act.label(), "group": "assets", "bytes": size}));
            match act {
                Action::Current => {
                    skipped_same += 1;
                    new_assets.insert(rel.to_string(), json!({"sha": want, "cur": want, "size": size, "mtime": mtime_ms(&path)}));
                }
                Action::Add | Action::Update => todo.push((rel, *size, want, act)),
                Action::KeepModified | Action::KeepUncommitted => {
                    if let (Some(c), Some(m)) = (&current, &meta) {
                        // remember the user's file so the next sync does not hash it again
                        let mut r = rec.cloned().unwrap_or(json!({}));
                        r["cur"] = json!(c);
                        r["size"] = json!(m.len());
                        r["mtime"] = json!(mtime_ms(&path));
                        new_assets.insert(rel.to_string(), r);
                    }
                    kept.push(rel.to_string());
                }
            }
        }
        let total = todo.len();
        let bytes_total: u64 = todo.iter().map(|t| t.1).sum();
        for (i, (rel, size, want, act)) in todo.into_iter().enumerate() {
            let Some(src) = srcs.iter().find(|s| s.has(rel, size, want)) else {
                unavailable.push(rel.to_string());
                bump(&mut pending, "assets");
                continue;
            };
            if !apply {
                bump(&mut pending, "assets");
                changed.push(rel.to_string());
                continue;
            }
            if let Some(p) = progress {
                p(&Progress { done: i, total, bytes_done: bytes_copied, bytes_total, file: rel });
            }
            journal.begin(rel, if act == Action::Update { "update" } else { "add" }, "asset")?;
            let bk = journal.backup_rel(rel);
            // the old file is kept (hard link or copy) only once the new content is complete and verified
            let keep_old = || if act == Action::Update { crate::safefs::backup(root, rel, &bk) } else { Ok(()) };
            match src.copy_to(rel, want, root, &keep_old) {
                Ok(n) => {
                    journal.done(rel, want)?;
                    bytes_copied += n;
                    let path = root.join(crate::platform::native(rel));
                    new_assets.insert(rel.to_string(), json!({"sha": want, "cur": want, "size": size, "mtime": mtime_ms(&path)}));
                    changed.push(rel.to_string());
                    if gi.tracked.contains(rel) {
                        to_commit.push(rel.to_string());
                    }
                    cut_off(&journal)?;
                }
                Err(e) => {
                    // a damaged source or a refused path: the file stays as it was, the rest of the sync goes on
                    source_problems.push(e);
                    unavailable.push(rel.to_string());
                }
            }
        }
        if apply {
            if let Some(p) = progress {
                p(&Progress { done: total, total, bytes_done: bytes_copied, bytes_total, file: "" });
            }
            if gi.is_repo {
                let untracked: Vec<&str> = bundle.assets.iter().map(|a| a.0).filter(|r| !gi.tracked.contains(*r)).collect();
                write_exclude(root, &untracked)?;
            }
        }
    }

    // ---- Root.tsx: add the diagnostics compositions when they are missing (never replaces the file's content)
    let mut registration = json!({"file": "src/Root.tsx", "status": "absent"});
    if let Ok(root_tsx) = crate::safefs::safe_path(root, "src/Root.tsx") {
        if let Ok(cur) = std::fs::read_to_string(&root_tsx) {
            let have = |name: &str| root.join("src").join("diagnostics").join(format!("{name}.tsx")).is_file() || (!apply && bundle.files.iter().any(|(r, _)| *r == format!("src/diagnostics/{name}.tsx")));
            match patch_root_tsx(&cur, &registrations(), &have) {
                Ok((_, added)) if added.is_empty() => registration["status"] = json!("current"),
                Ok((new, added)) => {
                    registration["added"] = json!(added);
                    if apply {
                        journal.begin("src/Root.tsx", "update", "text")?;
                        crate::safefs::backup(root, "src/Root.tsx", &journal.backup_rel("src/Root.tsx"))?;
                        crate::safefs::write_atomic(root, "src/Root.tsx", new.as_bytes())?;
                        journal.done("src/Root.tsx", &sha(new.as_bytes()))?;
                        registration["status"] = json!("patched");
                        changed.push("src/Root.tsx".into());
                        if gi.tracked.contains("src/Root.tsx") && !gi.dirty.contains("src/Root.tsx") {
                            to_commit.push("src/Root.tsx".into());
                        }
                    } else {
                        registration["status"] = json!("pending");
                        bump(&mut pending, "engine");
                        changed.push("src/Root.tsx".into());
                    }
                }
                Err(e) => {
                    registration["status"] = json!("manual");
                    registration["reason"] = json!(e);
                }
            }
        }
    }

    let mut committed = None;
    let mut commit_hash: Option<String> = None;
    let backup_dir = if journal.file.is_some() { Some(format!("{BACKUP_DIR}/{stamp}")) } else { None };
    if apply {
        let m = json!({
            "studioVersion": env!("CARGO_PKG_VERSION"), "bundle": bundle_id, "assetPack": pack_id,
            "assetsComplete": with_assets && unavailable.is_empty(), "updatedAt": now_iso(), "files": new_manifest, "assets": new_assets,
        });
        let same = ["studioVersion", "bundle", "assetPack", "assetsComplete", "files", "assets"].iter().all(|k| doc[*k] == m[*k]);
        if !same {
            crate::safefs::write_atomic(root, MANIFEST, serde_json::to_string(&m).unwrap().as_bytes())?;
        }
        to_commit.sort();
        to_commit.dedup();
        if do_commit && gi.is_repo && !to_commit.is_empty() {
            // paths the project ignores (.gitignore) are left alone: they are still updated on disk
            let mut ignored: HashSet<String> = HashSet::new();
            for chunk in to_commit.chunks(80) {
                let mut a = vec!["check-ignore", "--"];
                a.extend(chunk.iter().map(|s| s.as_str()));
                if let Ok(o) = git(root, &a) {
                    ignored.extend(o.stdout.lines().map(|l| l.trim().trim_matches('"').to_string()));
                }
            }
            let paths: Vec<&str> = to_commit.iter().filter(|p| !ignored.contains(*p) || gi.tracked.contains(*p)).map(|s| s.as_str()).collect();
            for chunk in paths.chunks(80) {
                let mut add = vec!["add", "--"];
                add.extend(chunk.iter().copied());
                let _ = git(root, &add);
            }
            if !paths.is_empty() {
                let n_assets = paths.iter().filter(|p| classify(p) == Class::Asset).count();
                let msg = if n_assets == 0 {
                    format!("Studio v{}：更新製作管線（{} 個檔案）", env!("CARGO_PKG_VERSION"), paths.len())
                } else {
                    format!("Studio v{}：更新製作管線（{} 個檔案，其中 {} 個資產）", env!("CARGO_PKG_VERSION"), paths.len(), n_assets)
                };
                // one commit for all paths (a path list on the command line could exceed its length limit).
                // The project's own git hooks run as for any other commit: when a hook refuses it, the files stay
                // updated on disk and staged, and the reason is reported instead of being bypassed.
                let list = crate::safefs::write_atomic(root, ".studio/pipeline-commit.txt", paths.join("\n").as_bytes())?;
                let spec = format!("--pathspec-from-file={}", list.to_string_lossy());
                let o = git_commit(root, &["commit", "--quiet", "-m", &msg, &spec])?;
                let _ = std::fs::remove_file(&list);
                if o.ok() {
                    commit_hash = git(root, &["rev-parse", "HEAD"]).ok().filter(|h| h.ok()).map(|h| h.stdout.trim().to_string());
                    committed = Some(json!(true));
                } else {
                    committed = Some(json!(o.combined().trim().chars().take(300).collect::<String>()));
                }
            }
        }
    }
    journal.finish(commit_hash.as_deref())?;
    Ok(json!({
        "ok": true,
        "root": clean_path(root),
        "studioVersion": env!("CARGO_PKG_VERSION"),
        "bundle": bundle_id,
        "assetPack": {"id": pack_id, "files": bundle.assets.len(), "bytes": bundle.assets.iter().map(|a| a.1).sum::<u64>(), "sources": source_names, "problems": source_problems},
        "project": {"bundle": doc["bundle"], "assetPack": doc["assetPack"], "studioVersion": doc["studioVersion"], "updatedAt": doc["updatedAt"]},
        "applied": apply,
        "changed": changed,
        "kept": kept,
        "blocked": blocked,
        "unchanged": skipped_same,
        "unavailable": unavailable,
        "pending": pending,
        "bytesCopied": bytes_copied,
        "registration": registration,
        "committed": committed,
        "commit": commit_hash,
        "recovered": recovered,
        "backup": backup_dir,
        "files": files,
    }))
}

/// Read-only: is this project behind this build? (manifest older than the embedded bundle, or files pending)
pub fn status(root: &Path) -> Result<Value, String> {
    let plan = sync_with(root, Options { apply: false, commit: false, ..Default::default() })?;
    if plan.get("skipped").is_some() {
        return Ok(plan);
    }
    let n = plan["changed"].as_array().map(|a| a.len()).unwrap_or(0);
    let un = plan["unavailable"].as_array().map(|a| a.len()).unwrap_or(0);
    let p = &plan["pending"];
    Ok(json!({
        "ok": true, "root": plan["root"], "current": n == 0 && un == 0,
        "build": versions(), "project": plan["project"],
        "pending": {"scripts": p["scripts"], "engine": p["engine"], "generators": p["generators"], "docs": p["docs"], "index": p["index"], "assets": p["assets"],
                    "kept": plan["kept"].as_array().map(|a| a.len()).unwrap_or(0), "total": n, "unavailable": un},
        "kept": plan["kept"], "unavailable": plan["unavailable"], "registration": plan["registration"],
        "assetPack": assetpack::status(),
    }))
}

/// Called right before a job starts (queue) — the regression guard for "new exe, project still on old scripts".
/// Brings the job's folder up to this build. `others_running`: another job is running in the same folder; scripts
/// are then not replaced under it — if anything is pending the job is refused (it would run a mix of versions).
/// Returns the lines to log.
pub fn ensure_current(root: &Path, others_running: bool, progress: Option<&dyn Fn(&Progress)>) -> Result<Vec<String>, String> {
    if !is_pipeline_project(root) {
        return Ok(vec![]);
    }
    if others_running {
        let plan = sync_with(root, Options { apply: false, commit: false, ..Default::default() })?;
        let n = plan["changed"].as_array().map(|a| a.len()).unwrap_or(0);
        if n > 0 {
            return Err(format!(
                "這個專案的製作管線比目前的 Studio（v{}）舊，還有 {n} 個檔案要更新，但另一個工作正在這個資料夾執行，無法安全更新。請等該工作結束後按「重試」。",
                env!("CARGO_PKG_VERSION")
            ));
        }
        return Ok(vec![]);
    }
    let v = sync_with(root, Options { progress, ..Default::default() })?;
    let mut lines = vec![];
    let n = v["changed"].as_array().map(|a| a.len()).unwrap_or(0);
    if n > 0 || v["kept"].as_array().is_some_and(|a| !a.is_empty()) {
        lines.push(summary(&v));
    }
    if let Some(u) = v["unavailable"].as_array().filter(|a| !a.is_empty()) {
        lines.push(format!(
            "⚠ 有 {} 個 3D／音訊資產無法更新：找不到這個版本的資產包（{}）。用到這些資產的工作可能失敗；請把 {} 放到 {}，或重新安裝 Studio。",
            u.len(),
            assetpack::expected_id(),
            assetpack::PACK_NAME,
            clean_path(&crate::util::data_dir().join("assets"))
        ));
    }
    if let Some(b) = v["blocked"].as_array().filter(|a| !a.is_empty()) {
        lines.push(format!(
            "⚠ 有 {} 個檔案沒有更新：專案裡的路徑是連結（symlink／junction），Studio 不會透過連結寫入。第一個：{}",
            b.len(),
            b[0]["reason"].as_str().unwrap_or("")
        ));
    }
    if let Some(r) = v["recovered"].as_object() {
        lines.push(format!(
            "上一次管線同步沒有完成（{}）：已清除未寫完的暫存檔並接續完成，舊檔案備份在 {}",
            r.get("interrupted").and_then(|x| x.as_str()).unwrap_or(""),
            r.get("backup").and_then(|x| x.as_str()).unwrap_or("")
        ));
    }
    if let Some(e) = v["committed"].as_str() {
        lines.push(format!("⚠ 管線檔案已更新，但 git commit 沒有成功（專案的 hook 或設定拒絕）：{e}"));
    }
    if v["registration"]["status"] == "manual" {
        lines.push(format!("⚠ 無法自動在 src/Root.tsx 註冊 3D 引擎的診斷畫面：{}", v["registration"]["reason"].as_str().unwrap_or("")));
    }
    Ok(lines)
}

/// One-line summary for the splash / production log.
pub fn summary(v: &Value) -> String {
    let all: Vec<&str> = v["changed"].as_array().map(|a| a.iter().filter_map(|x| x.as_str()).collect()).unwrap_or_default();
    let n_assets = all.iter().filter(|r| classify(r) == Class::Asset).count();
    let n = all.len() - n_assets;
    let kept: Vec<&str> = v["kept"].as_array().map(|a| a.iter().filter_map(|x| x.as_str()).collect()).unwrap_or_default();
    let mut s = if all.is_empty() {
        "製作管線已是最新".to_string()
    } else if n_assets == 0 {
        format!("已更新 {n} 個管線檔案（v{}）", env!("CARGO_PKG_VERSION"))
    } else {
        format!("已更新 {n} 個管線檔案、{n_assets} 個 3D／音訊資產（v{}）", env!("CARGO_PKG_VERSION"))
    };
    if !kept.is_empty() {
        let shown = kept.iter().take(6).copied().collect::<Vec<_>>().join("、");
        s.push_str(&format!("；保留你修改過的：{shown}{}", if kept.len() > 6 { format!(" 等 {} 個", kept.len()) } else { String::new() }));
    }
    s
}

#[cfg(test)]
mod tests {
    use super::*;

    fn pipeline_dir() -> PathBuf {
        Path::new(env!("CARGO_MANIFEST_DIR")).join("../../pipeline")
    }

    fn new_repo(name: &str) -> PathBuf {
        let d = crate::util::test_tmp().join(format!("pikara-psync-{name}-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir_all(d.join("scripts")).unwrap();
        std::fs::write(d.join("package.json"), "{}").unwrap();
        std::fs::write(d.join("scripts/render.mjs"), "old render").unwrap();
        d
    }

    fn commit_all(d: &Path) {
        let g = |a: &[&str]| git(d, a).unwrap();
        g(&["init", "-q"]);
        g(&["add", "-A"]);
        git_commit(d, &["commit", "-q", "-m", "init"]).unwrap();
    }

    #[test]
    fn decisions() {
        use Action::*;
        assert_eq!(decide(None, "w", None, false, false), Add);
        assert_eq!(decide(Some("w"), "w", None, false, false), Current);
        // written by Studio before, untouched → update
        assert_eq!(decide(Some("old"), "w", Some("old"), false, false), Update);
        // user edited Studio's copy → keep
        assert_eq!(decide(Some("mine"), "w", Some("old"), true, false), KeepModified);
        // legacy project: committed, clean → update (old version stays in git)
        assert_eq!(decide(Some("old"), "w", None, true, false), Update);
        // legacy project with uncommitted edits → keep
        assert_eq!(decide(Some("old"), "w", None, false, false), KeepUncommitted);
        assert_eq!(decide(Some("mine"), "w", Some("old"), false, true), Update);
    }

    #[test]
    fn crlf_is_ignored() {
        assert_eq!(sha(b"a\r\nb\r\n"), sha(b"a\nb\n"));
        assert_ne!(sha(b"a\nb"), sha(b"a\nc"));
        assert_ne!(sha(b"a\rb"), sha(b"ab"), "a lone CR is content");
    }

    #[test]
    fn classification_rules() {
        use Class::*;
        assert_eq!(classify("scripts/render.mjs"), Text);
        assert_eq!(classify("scripts/test_x.py"), None);
        assert_eq!(classify("scripts/sub/x.py"), None);
        assert_eq!(classify("src/engine3d/Stage3D.tsx"), Text);
        assert_eq!(classify("src/Root.tsx"), None, "the project's own file is never replaced");
        assert_eq!(classify("src/acts/ep01/S01.tsx"), None);
        assert_eq!(classify("assets3d/blender/pk_common.py"), Text);
        assert_eq!(classify("assets3d/blender/__pycache__/pk_common.cpython-313.pyc"), None);
        assert_eq!(classify("public/assets/models/manifest.json"), Text);
        assert_eq!(classify("public/assets/models/cpu.glb"), Asset);
        assert_eq!(classify("public/assets/models/thumbs/cpu.beauty.png"), Asset);
        assert_eq!(classify("public/assets/hdri/studio_dark_gold.hdr"), Asset);
        assert_eq!(classify("public/assets/library/library.json"), Text);
        assert_eq!(classify("public/assets/library/music/calm_science_01.m4a"), Asset);
        // the user's own library is never shipped and never touched
        assert_eq!(classify("public/assets/library/library.user.json"), None);
        assert_eq!(classify("public/assets/library/user/my_song.m4a"), None);
        assert_eq!(classify("public/assets/audio/mix/ep01.wav"), None);
        assert_eq!(classify("public/fonts/x.otf"), None);
    }

    /// Every file of the managed pipeline folders is shipped (embedded text or asset index) or excluded by a named
    /// rule — and the embedded lists are exactly what the rules select from the source tree (a stale build script
    /// output, or a script that is neither shipped nor excluded, fails here).
    #[test]
    fn embedded_lists_match_pipeline_dir() {
        let dir = pipeline_dir();
        let walked = walk_managed(&dir);
        let text: Vec<&str> = walked.iter().filter(|(_, c)| *c == Class::Text).map(|(r, _)| r.as_str()).collect();
        let assets: Vec<&str> = walked.iter().filter(|(_, c)| *c == Class::Asset).map(|(r, _)| r.as_str()).collect();
        let emb: Vec<&str> = FILES.iter().map(|f| f.0).collect();
        let emb_assets: Vec<&str> = ASSETS.iter().map(|f| f.0).collect();
        let missing: Vec<&&str> = text.iter().filter(|r| !emb.contains(r)).collect();
        assert!(missing.is_empty(), "pipeline files not embedded in pipeline_sync::FILES (rebuild; or add to NOT_SHIPPED in pipeline_rules.rs): {missing:?}");
        let gone: Vec<&&str> = emb.iter().filter(|r| !text.contains(r)).collect();
        assert!(gone.is_empty(), "embedded files that no longer exist in pipeline/: {gone:?}");
        let missing: Vec<&&str> = assets.iter().filter(|r| !emb_assets.contains(r)).collect();
        assert!(missing.is_empty(), "assets not in the embedded index: {missing:?}");
        // scripts: each file directly in pipeline/scripts is embedded or named in the exclusion rules, never both
        let mut undecided = vec![];
        for e in std::fs::read_dir(dir.join("scripts")).unwrap().flatten() {
            let name = e.file_name().to_string_lossy().to_string();
            if e.path().is_dir() {
                continue;
            }
            let excluded = NOT_SHIPPED.contains(&name.as_str()) || NOT_SHIPPED_PREFIXES.iter().any(|p| name.starts_with(p)) || SKIP_SUFFIXES.iter().any(|s| name.ends_with(s));
            let shipped = emb.contains(&format!("scripts/{name}").as_str());
            if excluded == shipped {
                undecided.push(name);
            }
        }
        assert!(undecided.is_empty(), "scripts that are neither shipped nor excluded (or both): {undecided:?}");
        for s in REQUIRED_SCRIPTS {
            assert!(emb.contains(&format!("scripts/{s}").as_str()), "required script scripts/{s} is not in this build");
        }
        // the engine and its diagnostics composition
        for f in ["src/engine3d/index.ts", "src/engine3d/Stage3D.tsx", "src/diagnostics/Engine3DProbe.tsx", "docs/AGENT_BRIEF.md", "public/assets/models/manifest.json"] {
            assert!(emb.contains(&f), "{f} is not in this build");
        }
        // nothing of the user's library, no caches
        for r in emb.iter().chain(emb_assets.iter()) {
            assert!(!r.contains("library/user/") && !r.ends_with("library.user.json") && !r.contains("__pycache__") && !r.ends_with(".pyc"), "{r} must not be shipped");
        }
        // an embedded text file is small; binaries belong in the pack
        for (r, b) in FILES {
            assert!(b.len() < 4 << 20, "{r} is {} bytes — large binaries belong in ASSET_DIRS, not in the exe", b.len());
        }
        // the guard that keeps 「什么」 from becoming 「什幺」 must be in the shipped make_cn.py
        let make_cn = FILES.iter().find(|(r, _)| *r == "scripts/make_cn.py").unwrap().1;
        assert!(String::from_utf8_lossy(make_cn).contains("BROKEN"));
    }

    /// Engine sources are synced into projects created by older versions: everything they import relatively must be
    /// shipped with them, or be one of the long-standing project files listed here.
    #[test]
    fn embedded_sources_import_only_shipped_or_known_project_files() {
        const PROJECT_FILES: &[&str] = &["src/lib/anim", "src/lib/camera3d", "src/theme/fonts", "src/theme/palette"];
        let re = regex::Regex::new(r#"from\s+'(\.{1,2}/[^']+)'"#).unwrap();
        let mut bad = vec![];
        for (rel, bytes) in FILES.iter().filter(|(r, _)| r.starts_with("src/")) {
            let dir: Vec<&str> = rel.rsplitn(2, '/').nth(1).unwrap().split('/').collect();
            for c in re.captures_iter(&String::from_utf8_lossy(bytes)) {
                let mut parts = dir.clone();
                for seg in c[1].split('/') {
                    match seg {
                        "." => {}
                        ".." => {
                            parts.pop();
                        }
                        s => parts.push(s),
                    }
                }
                let target = parts.join("/");
                let shipped = FILES.iter().any(|(r, _)| *r == target || *r == format!("{target}.ts") || *r == format!("{target}.tsx") || *r == format!("{target}/index.ts"));
                if !shipped && !PROJECT_FILES.contains(&target.as_str()) {
                    bad.push(format!("{rel} → {target}"));
                }
            }
        }
        assert!(bad.is_empty(), "embedded sources import files that old projects may not have (ship them or list them): {bad:?}");
    }

    // ------------------------------------------------------------------ sync on small synthetic bundles
    //
    // These tests never copy the real pipeline: each one installs a handful of generated files (a few KB) into a
    // fresh folder under `util::test_tmp()`. The full sync of the real assets is an integration test
    // (`tests/pipeline_sync_full.rs`, ignored unless asked for).

    /// A tiny pipeline: 5 text files and 4 "assets" whose content depends on `version`.
    struct Fake {
        dir: PathBuf,
        files: Vec<(String, Vec<u8>)>,
        assets: Vec<(String, u64, String)>,
    }

    fn fake(version: &str) -> Fake {
        let dir = crate::util::test_tmp().join(format!("pikara-psync-src-{}", uuid::Uuid::new_v4()));
        let text = |name: &str| format!("// {name} — {version}\n").into_bytes();
        let files: Vec<(String, Vec<u8>)> = ["scripts/render.mjs", "scripts/director_plan.py", "src/engine3d/index.ts", "docs/GUIDE.md", "public/assets/models/manifest.json"]
            .iter()
            .map(|r| (r.to_string(), text(r)))
            .collect();
        let mut assets = vec![];
        for (rel, len) in [("public/assets/models/a.glb", 40_000usize), ("public/assets/models/thumbs/a.png", 900), ("public/assets/hdri/s.hdr", 5_000), ("public/assets/library/music/m.m4a", 2_000)] {
            let bytes: Vec<u8> = format!("{rel}|{version}|").bytes().cycle().take(len).collect();
            let p = dir.join(rel);
            std::fs::create_dir_all(p.parent().unwrap()).unwrap();
            std::fs::write(&p, &bytes).unwrap();
            let (size, sha) = assetpack::file_sha(&p).unwrap();
            assets.push((rel.to_string(), size, sha));
        }
        Fake { dir, files, assets }
    }

    impl Fake {
        fn text(&self) -> Vec<(&str, &[u8])> {
            self.files.iter().map(|(r, b)| (r.as_str(), b.as_slice())).collect()
        }
        fn index(&self) -> Vec<(&str, u64, &str)> {
            self.assets.iter().map(|(r, s, h)| (r.as_str(), *s, h.as_str())).collect()
        }
        fn source(&self) -> assetpack::Source {
            assetpack::Source::Dir(self.dir.clone())
        }
    }

    impl Drop for Fake {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.dir);
        }
    }

    fn all_present(d: &Path, fk: &Fake) {
        for (rel, bytes) in &fk.files {
            assert_eq!(sha(&std::fs::read(d.join(rel)).unwrap()), sha(bytes), "{rel}");
        }
        for (rel, size, want) in &fk.assets {
            let (s, h) = assetpack::file_sha(&d.join(rel)).unwrap();
            assert_eq!((s, h.as_str()), (*size, want.as_str()), "{rel}");
        }
    }

    fn no_tmp_files(d: &Path) {
        fn walk(p: &Path, out: &mut Vec<PathBuf>) {
            for e in std::fs::read_dir(p).into_iter().flatten().flatten() {
                let q = e.path();
                if q.is_dir() {
                    if e.file_name() != ".git" {
                        walk(&q, out);
                    }
                } else if q.to_string_lossy().ends_with(crate::safefs::TMP_SUFFIX) {
                    out.push(q);
                }
            }
        }
        let mut left = vec![];
        walk(d, &mut left);
        assert!(left.is_empty(), "temporary files left behind: {left:?}");
    }

    #[test]
    fn sync_adds_then_skips_unchanged_keeps_user_files_and_force_restores_with_backup() {
        let d = new_repo("assets");
        std::fs::create_dir_all(d.join("public/assets/library/user")).unwrap();
        std::fs::write(d.join("public/assets/library/user/mine.m4a"), b"my music").unwrap();
        std::fs::write(d.join("public/assets/library/library.user.json"), b"{\"items\":[]}").unwrap();
        commit_all(&d);
        let fk = fake("v1");
        let (tf, ta) = (fk.text(), fk.index());
        let b = Bundle { files: &tf, assets: &ta };
        let seen = std::sync::Mutex::new(vec![]);
        let prog = |p: &Progress| seen.lock().unwrap().push((p.done, p.total));
        let r = sync_with(&d, Options { bundle: Some(b), sources: Some(vec![fk.source()]), progress: Some(&prog), ..Default::default() }).unwrap();
        assert_eq!(r["changed"].as_array().unwrap().len(), 9, "{}", r["changed"]);
        assert!(r["unavailable"].as_array().unwrap().is_empty() && r["blocked"].as_array().unwrap().is_empty());
        assert_eq!(seen.lock().unwrap().last().copied(), Some((4, 4)), "progress reaches the end");
        all_present(&d, &fk);
        no_tmp_files(&d);
        assert_eq!(r["committed"], json!(true));
        // the replaced script is in the backup of this sync, and the journal moved there
        let bk = d.join(r["backup"].as_str().unwrap());
        assert_eq!(std::fs::read_to_string(bk.join("scripts/render.mjs")).unwrap(), "old render");
        assert!(bk.join("journal.jsonl").is_file() && !d.join(JOURNAL).exists());
        // binaries are not committed and not shown as untracked (exact paths in .git/info/exclude); the index is text
        let st = git(&d, &["status", "--porcelain", "--untracked-files=all"]).unwrap().stdout;
        assert_eq!(st.trim(), "", "{st}");
        let tracked = git(&d, &["ls-files", "--", "public/assets"]).unwrap().stdout;
        assert!(!tracked.contains(".glb") && !tracked.contains(".hdr"), "{tracked}");
        assert!(tracked.contains("public/assets/models/manifest.json"));

        // unchanged content (same SHA-256) is skipped: nothing is written, no backup folder, files keep their mtime
        let before: Vec<Option<i64>> = fk.assets.iter().map(|a| mtime_ms(&d.join(&a.0))).collect();
        for rehash in [false, true] {
            let again = sync_with(&d, Options { bundle: Some(b), sources: Some(vec![fk.source()]), rehash, ..Default::default() }).unwrap();
            assert!(again["changed"].as_array().unwrap().is_empty(), "{}", again["changed"]);
            assert_eq!(again["unchanged"], 9);
            assert_eq!(again["bytesCopied"], 0);
            assert!(again["backup"].is_null());
        }
        assert_eq!(before, fk.assets.iter().map(|a| mtime_ms(&d.join(&a.0))).collect::<Vec<_>>());

        // a model the user adds is still visible to git (folders are not excluded); the user's library is untouched
        std::fs::write(d.join("public/assets/models/my_part.glb"), b"glb").unwrap();
        assert!(git(&d, &["status", "--porcelain", "--untracked-files=all"]).unwrap().stdout.contains("public/assets/models/my_part.glb"));
        assert_eq!(std::fs::read(d.join("public/assets/library/user/mine.m4a")).unwrap(), b"my music");
        assert_eq!(std::fs::read(d.join("public/assets/library/library.user.json")).unwrap(), b"{\"items\":[]}");

        // the user replaces a shipped asset → kept and reported
        let first = fk.assets[0].0.as_str();
        std::fs::write(d.join(first), b"my own version").unwrap();
        let r = sync_with(&d, Options { bundle: Some(b), sources: Some(vec![fk.source()]), ..Default::default() }).unwrap();
        assert!(r["kept"].as_array().unwrap().iter().any(|k| k == first), "{}", r["kept"]);
        assert_eq!(std::fs::read(d.join(first)).unwrap(), b"my own version");
        // a deleted asset comes back; --force restores the replaced one and keeps the user's version in the backup
        let last = fk.assets[3].0.as_str();
        std::fs::remove_file(d.join(last)).unwrap();
        std::thread::sleep(std::time::Duration::from_millis(5));
        let r = sync_with(&d, Options { force: true, bundle: Some(b), sources: Some(vec![fk.source()]), ..Default::default() }).unwrap();
        assert_eq!(r["changed"].as_array().unwrap().len(), 2, "{}", r["changed"]);
        all_present(&d, &fk);
        assert_eq!(std::fs::read(d.join(r["backup"].as_str().unwrap()).join(first)).unwrap(), b"my own version");
        no_tmp_files(&d);
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn interrupted_sync_leaves_no_broken_file_and_the_next_sync_recovers() {
        let d = new_repo("interrupt");
        commit_all(&d);
        let fk = fake("v1");
        let (tf, ta) = (fk.text(), fk.index());
        let b = Bundle { files: &tf, assets: &ta };
        // cut off after 3 files
        let e = sync_with(&d, Options { bundle: Some(b), sources: Some(vec![fk.source()]), fail_after: Some(3), ..Default::default() }).unwrap_err();
        assert!(e.contains("中斷"), "{e}");
        assert!(d.join(JOURNAL).is_file(), "the journal of the unfinished sync is still there");
        // every managed file is either absent, the old version, or complete — never partial
        for (rel, bytes) in &fk.files {
            if let Ok(cur) = std::fs::read(d.join(rel)) {
                assert!(sha(&cur) == sha(bytes) || cur == b"old render", "{rel} is partial");
            }
        }
        // …and the process died while the next file was being written: a temporary file and a "begin" line remain
        let dying = fk.assets[0].0.as_str();
        std::fs::create_dir_all(d.join(dying).parent().unwrap()).unwrap();
        std::fs::write(crate::safefs::tmp_path(&d.join(dying)), b"half of the fi").unwrap();
        {
            use std::io::Write;
            let mut j = std::fs::OpenOptions::new().append(true).open(d.join(JOURNAL)).unwrap();
            writeln!(j, "{}", json!({"begin": dying, "kind": "add", "class": "asset"})).unwrap();
        }
        assert!(!d.join(dying).exists(), "the destination was never touched by the unfinished copy");

        let r = sync_with(&d, Options { bundle: Some(b), sources: Some(vec![fk.source()]), ..Default::default() }).unwrap();
        let rec = &r["recovered"];
        assert_eq!(rec["completed"].as_array().unwrap().len(), 3, "{rec}");
        assert_eq!(rec["inFlight"], json!([dying]));
        assert_eq!(rec["removedTemporaryFiles"].as_array().unwrap().len(), 1, "{rec}");
        all_present(&d, &fk);
        no_tmp_files(&d);
        assert!(!d.join(JOURNAL).exists());
        assert!(d.join(rec["backup"].as_str().unwrap()).join("journal.interrupted.jsonl").is_file());
        // the files the first attempt wrote are committed together with the rest: nothing is left dirty
        assert_eq!(r["committed"], json!(true));
        assert_eq!(git(&d, &["status", "--porcelain", "--untracked-files=all"]).unwrap().stdout.trim(), "");
        // recovering again finds nothing
        assert!(recover(&d).unwrap().is_none());
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn rollback_restores_the_previous_versions_and_spares_files_changed_since() {
        let d = new_repo("rollback");
        commit_all(&d);
        let v1 = fake("v1");
        let (t1, a1) = (v1.text(), v1.index());
        sync_with(&d, Options { bundle: Some(Bundle { files: &t1, assets: &a1 }), sources: Some(vec![v1.source()]), ..Default::default() }).unwrap();
        let manifest_v1 = read_manifest_doc(&d);
        std::thread::sleep(std::time::Duration::from_millis(5));
        // v2: every file changes, and one new text file arrives
        let mut v2 = fake("v2");
        v2.files.push(("scripts/new_tool.py".into(), b"# new in v2\n".to_vec()));
        let (t2, a2) = (v2.text(), v2.index());
        let r = sync_with(&d, Options { bundle: Some(Bundle { files: &t2, assets: &a2 }), sources: Some(vec![v2.source()]), ..Default::default() }).unwrap();
        assert_eq!(r["changed"].as_array().unwrap().len(), 10, "{}", r["changed"]);
        all_present(&d, &v2);
        let stamp = r["backup"].as_str().unwrap().rsplit('/').next().unwrap().to_string();
        assert_eq!(backups(&d)[0]["stamp"], json!(stamp));
        // the user edits one of the updated files after the sync
        std::fs::write(d.join("docs/GUIDE.md"), b"my notes").unwrap();

        let rb = rollback(&d, None, false).unwrap();
        assert_eq!(rb["stamp"], json!(stamp));
        assert_eq!(rb["removed"], json!(["scripts/new_tool.py"]));
        assert_eq!(rb["restored"].as_array().unwrap().len(), 8, "{rb}");
        assert_eq!(rb["skipped"].as_array().unwrap().len(), 1, "{rb}");
        assert!(rb["commit"].is_string(), "the sync's commit is reported so it can be reverted");
        assert!(!d.join("scripts/new_tool.py").exists());
        assert_eq!(std::fs::read(d.join("docs/GUIDE.md")).unwrap(), b"my notes", "a file changed since the sync is not overwritten");
        for (rel, bytes) in v1.files.iter().filter(|f| f.0 != "docs/GUIDE.md") {
            assert_eq!(sha(&std::fs::read(d.join(rel)).unwrap()), sha(bytes), "{rel} is back to v1");
        }
        for (rel, _, want) in &v1.assets {
            assert_eq!(&assetpack::file_sha(&d.join(rel)).unwrap().1, want, "{rel} is back to v1");
        }
        assert_eq!(read_manifest_doc(&d)["files"], manifest_v1["files"]);
        no_tmp_files(&d);
        // the same sync cannot be rolled back twice
        assert!(rollback(&d, Some(&stamp), false).unwrap_err().contains("已經回滾"));
        // names that could leave the backup folder are refused
        assert!(rollback(&d, Some("../.."), false).is_err());
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn a_link_inside_the_project_is_never_written_through() {
        let d = new_repo("links");
        commit_all(&d);
        let outside = crate::util::test_tmp().join(format!("pikara-psync-outside-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir_all(outside.join("models")).unwrap();
        std::fs::write(outside.join("models/a.glb"), b"someone else's file").unwrap();
        std::fs::create_dir_all(d.join("public")).unwrap();
        if !crate::safefs::testutil::link_dir(&outside, &d.join("public").join("assets")) {
            eprintln!("skipped: this platform did not allow creating a directory link");
            let _ = std::fs::remove_dir_all(&d);
            let _ = std::fs::remove_dir_all(&outside);
            return;
        }
        let fk = fake("v1");
        let (tf, ta) = (fk.text(), fk.index());
        let r = sync_with(&d, Options { force: true, bundle: Some(Bundle { files: &tf, assets: &ta }), sources: Some(vec![fk.source()]), ..Default::default() }).unwrap();
        // everything under public/assets (4 assets + the manifest index) is refused and reported…
        let blocked = r["blocked"].as_array().unwrap();
        assert_eq!(blocked.len(), 5, "{blocked:?}");
        assert!(blocked.iter().all(|b| b["reason"].as_str().unwrap().contains("連結")));
        // …nothing outside the project was created, replaced or removed…
        assert_eq!(std::fs::read(outside.join("models/a.glb")).unwrap(), b"someone else's file");
        let mut names: Vec<String> = std::fs::read_dir(&outside).unwrap().flatten().map(|e| e.file_name().to_string_lossy().to_string()).collect();
        names.sort();
        assert_eq!(names, ["models"]);
        assert_eq!(std::fs::read_dir(outside.join("models")).unwrap().count(), 1);
        // …and the rest of the pipeline is still updated
        assert_eq!(r["changed"].as_array().unwrap().len(), 4, "{}", r["changed"]);
        assert!(d.join("scripts/director_plan.py").is_file());
        crate::safefs::testutil::unlink_dir(&d.join("public").join("assets"));
        let _ = std::fs::remove_dir_all(&d);
        let _ = std::fs::remove_dir_all(&outside);
    }

    #[test]
    fn commit_runs_the_projects_hooks_and_a_refusal_is_reported_not_bypassed() {
        let d = new_repo("hooks");
        commit_all(&d);
        let hook = d.join(".git/hooks/pre-commit");
        std::fs::create_dir_all(hook.parent().unwrap()).unwrap();
        std::fs::write(&hook, "#!/bin/sh\necho 'policy: commits are refused in this test' >&2\nexit 1\n").unwrap();
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            std::fs::set_permissions(&hook, std::fs::Permissions::from_mode(0o755)).unwrap();
        }
        let fk = fake("v1");
        let (tf, ta) = (fk.text(), fk.index());
        let r = sync_with(&d, Options { assets: false, bundle: Some(Bundle { files: &tf, assets: &ta }), ..Default::default() }).unwrap();
        // the hook ran and refused: no commit was forced through
        assert!(r["committed"].is_string(), "{}", r["committed"]);
        assert!(r["commit"].is_null());
        assert_eq!(git(&d, &["log", "--oneline"]).unwrap().stdout.lines().count(), 1);
        // the files are updated on disk all the same (the pipeline is usable), and the journal is closed
        for (rel, bytes) in &fk.files {
            assert_eq!(sha(&std::fs::read(d.join(rel)).unwrap()), sha(bytes), "{rel}");
        }
        assert!(!d.join(JOURNAL).exists());
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn sync_legacy_project_updates_committed_and_keeps_dirty() {
        let d = new_repo("legacy");
        std::fs::write(d.join("scripts/director_plan.py"), "old plan tool").unwrap();
        std::fs::write(d.join("scripts/export_release.py"), "project-only").unwrap();
        commit_all(&d);
        // uncommitted user edit
        std::fs::write(d.join("scripts/director_plan.py"), "my edit").unwrap();
        let fk = fake("v1");
        let (tf, ta) = (fk.text(), fk.index());
        let b = Bundle { files: &tf, assets: &ta };
        let text_only = || Options { assets: false, bundle: Some(b), ..Default::default() };

        let plan = sync_with(&d, Options { apply: false, ..text_only() }).unwrap();
        assert_eq!(std::fs::read_to_string(d.join("scripts/render.mjs")).unwrap(), "old render", "check mode must not write");
        assert!(!d.join(".studio").exists(), "check mode creates nothing");
        assert!(plan["kept"].as_array().unwrap().iter().any(|k| k == "scripts/director_plan.py"));
        assert_eq!(plan["pending"]["scripts"], 1);
        assert_eq!(plan["pending"]["engine"], 1);

        let r = sync_with(&d, text_only()).unwrap();
        assert_ne!(std::fs::read_to_string(d.join("scripts/render.mjs")).unwrap(), "old render");
        assert_eq!(std::fs::read_to_string(d.join("scripts/director_plan.py")).unwrap(), "my edit");
        assert_eq!(std::fs::read_to_string(d.join("scripts/export_release.py")).unwrap(), "project-only");
        assert_eq!(r["committed"], json!(true));
        // one commit, and the tree is clean except the user's edit
        let st = git(&d, &["status", "--porcelain"]).unwrap().stdout;
        assert_eq!(st.trim(), "M scripts/director_plan.py", "{st}");
        assert_eq!(git(&d, &["log", "--oneline"]).unwrap().stdout.lines().count(), 2);
        // second run: nothing to do; Studio's own files are now recorded
        let again = sync_with(&d, text_only()).unwrap();
        assert!(again["changed"].as_array().unwrap().is_empty(), "{}", again["changed"]);
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn missing_pack_is_reported_not_fatal_and_wrong_pack_is_never_used() {
        let d = new_repo("nopack");
        commit_all(&d);
        let fk = fake("v1");
        let (tf, ta) = (fk.text(), fk.index());
        // a pack built from another tree (same paths, other bytes): nothing may be taken from it
        let other = fake("some older release");
        let pak = other.dir.join("old.pak");
        assetpack::build(&other.dir, &pak).unwrap();
        let r = sync_with(&d, Options { bundle: Some(Bundle { files: &tf, assets: &ta }), sources: Some(vec![assetpack::open(&pak).unwrap()]), ..Default::default() }).unwrap();
        assert_eq!(r["unavailable"].as_array().unwrap().len(), 4);
        assert!(!d.join(&fk.assets[0].0).exists(), "an asset of another version must not be installed");
        assert!(d.join("scripts/director_plan.py").is_file(), "text files are still updated");
        assert_eq!(read_manifest_doc(&d)["assetsComplete"], json!(false));
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn root_tsx_registration_is_additive_and_idempotent() {
        let regs = registrations();
        assert!(regs.iter().any(|r| r.1 == "Engine3DProbe"), "{regs:?}");
        let have = |_: &str| true;
        // an old project's Root.tsx: only GpuProbe, plus the user's own composition
        let old = "import React from 'react';\nimport {Composition, Folder} from 'remotion';\nimport {GpuProbe} from './diagnostics/GpuProbe';\nimport {Mine} from './mine';\n\nexport const RemotionRoot: React.FC = () => (\n  <>\n    <Composition id=\"Mine\" component={Mine} durationInFrames={10} fps={30} width={10} height={10} />\n    <Folder name=\"Diagnostics\">\n      <Composition id=\"GpuProbe\" component={GpuProbe} durationInFrames={1} fps={60} width={1280} height={720} />\n    </Folder>\n  </>\n);\n";
        let (new, added) = patch_root_tsx(old, &regs, &have).unwrap();
        assert!(added.contains(&"Engine3DProbe".to_string()));
        assert!(new.contains("import {Engine3DProbe} from './diagnostics/Engine3DProbe';") && new.contains("id=\"Engine3DProbe\""));
        // nothing of the user's was removed, and every old line is still there in order
        let mut it = new.lines();
        for l in old.lines() {
            assert!(it.any(|x| x == l), "line lost or reordered: {l}");
        }
        assert_eq!(new.matches("id=\"GpuProbe\"").count(), 1);
        // the new composition sits inside the Diagnostics folder
        let f = new.find("<Folder name=\"Diagnostics\">").unwrap();
        let c = new.find("id=\"Engine3DProbe\"").unwrap();
        assert!(c > f && c < f + new[f..].find("</Folder>").unwrap());
        // idempotent
        let (again, added2) = patch_root_tsx(&new, &regs, &have).unwrap();
        assert!(added2.is_empty());
        assert_eq!(again, new);
        // this build's own Root.tsx needs nothing
        assert!(patch_root_tsx(ROOT_TSX, &regs, &have).unwrap().1.is_empty());
        // no Diagnostics folder → one is added before the root fragment closes; CRLF is kept
        let bare = "import React from 'react';\r\nexport const RemotionRoot = () => (\r\n  <>\r\n  </>\r\n);\r\n";
        let (n2, a2) = patch_root_tsx(bare, &regs, &have).unwrap();
        assert!(!a2.is_empty() && n2.contains("<Folder name=\"Diagnostics\">") && !n2.replace("\r\n", "").contains('\n'));
        // unknown structure → not touched, reason reported
        assert!(patch_root_tsx("export default 1;\n", &regs, &have).is_err());
        // the component file is not there (kept by the user / not synced) → no dangling import
        assert!(patch_root_tsx(old, &regs, &|_| false).unwrap().1.is_empty());
    }

    #[test]
    fn stale_manifest_is_detected_and_ensure_current_refuses_under_a_running_job() {
        let d = new_repo("stale");
        commit_all(&d);
        // a project last synced by an older Studio
        std::fs::create_dir_all(d.join(".studio")).unwrap();
        std::fs::write(d.join(MANIFEST), json!({"studioVersion": "0.3.4", "bundle": "0000000000000000", "files": {"scripts/render.mjs": sha(b"old render")}}).to_string()).unwrap();
        let st = status(&d).unwrap();
        assert_eq!(st["current"], false);
        assert_eq!(st["project"]["bundle"], "0000000000000000");
        assert_ne!(st["build"]["bundle"], st["project"]["bundle"]);
        // another job is running here: refuse instead of running a mix of versions
        let e = ensure_current(&d, true, None).unwrap_err();
        assert!(e.contains("比目前的 Studio") && e.contains("重試"), "{e}");
        assert_eq!(std::fs::read_to_string(d.join("scripts/render.mjs")).unwrap(), "old render");
        let _ = std::fs::remove_dir_all(&d);
    }
}
