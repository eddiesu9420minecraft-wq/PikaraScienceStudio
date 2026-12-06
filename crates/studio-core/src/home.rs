//! Home screen data: recent projects with their latest production, unfinished videos, background jobs and the
//! detected environment. Read-only and cheap: database rows, the cached hardware snapshot (no re-detection), and a
//! few small files (stat / one JSON). It never starts a probe, a Python process, a GPU query or a job, so opening
//! Home cannot disturb a running voice, render or production.

use crate::autopilot::Autopilot;
use crate::db::{self, Db};
use crate::queue::Queue;
use serde_json::{json, Value};
use std::path::Path;
use std::time::UNIX_EPOCH;

const ACTIVE: &[&str] = &["queued", "running", "waiting_agent", "paused", "paused_limit", "failed", "draft", "needs_merge"];

fn mtime_ms(p: &Path) -> Option<i64> {
    std::fs::metadata(p).ok()?.modified().ok()?.duration_since(UNIX_EPOCH).ok().map(|d| d.as_millis() as i64)
}

fn conn(db: &Db) -> std::sync::MutexGuard<'_, rusqlite::Connection> {
    db.lock().unwrap_or_else(|e| e.into_inner())
}

/// Recent projects (newest activity first) and unfinished productions.
pub fn projects(db: &Db, ap: &Autopilot) -> Result<Value, String> {
    let list = db::project_list(&conn(db))?;
    // production board items (cover, status, progress) — the same data as the 製作狀態 page
    let board = ap.board(None, 60).unwrap_or_default();
    let mut rows = vec![];
    for p in &list {
        let root = Path::new(&p.root_path);
        let exists = root.is_dir();
        let latest = board.iter().find(|x| x["projectId"].as_str() == Some(p.id.as_str()));
        // content modification: the narration file, falling back to the folder; newer production activity wins
        let content_ms = mtime_ms(&root.join(crate::platform::native("src/data/narration.json"))).or_else(|| mtime_ms(root));
        let prod_ms = latest.and_then(|x| x["finishedAt"].as_str().or(x["startedAt"].as_str()).or(x["createdAt"].as_str()))
            .and_then(|s| chrono::DateTime::parse_from_rfc3339(s).ok()).map(|d| d.timestamp_millis());
        let modified = content_ms.into_iter().chain(prod_ms).max();
        let n_prod = board.iter().filter(|x| x["projectId"].as_str() == Some(p.id.as_str())).count();
        rows.push(json!({
            "id": p.id, "name": p.name, "rootPath": p.root_path, "exists": exists,
            "modifiedMs": modified, "productions": n_prod,
            "latest": latest.map(|x| json!({"id": x["id"], "episode": x["episode"], "title": x["title"], "status": x["status"],
                "progress": x["progress"], "cover": x["cover"], "currentStep": x["currentStep"]})),
        }));
    }
    rows.sort_by_key(|r| std::cmp::Reverse(r["modifiedMs"].as_i64().unwrap_or(0)));
    let unfinished: Vec<Value> = board
        .iter()
        .filter(|x| x["status"].as_str().is_some_and(|s| ACTIVE.contains(&s)))
        .take(8)
        .map(|x| json!({"id": x["id"], "projectId": x["projectId"], "episode": x["episode"], "title": x["title"], "status": x["status"],
            "progress": x["progress"], "cover": x["cover"], "stageLabel": x["stageLabel"], "can": x["can"], "job": x["job"]}))
        .collect();
    Ok(json!({"projects": rows, "unfinished": unfinished}))
}

/// Detected environment. `project` = the project whose voice / render setup is shown (current project).
pub fn environment(db: &Db, q: &Queue, project_root: Option<&Path>) -> Value {
    let settings = db::settings_get(&conn(db));
    // cached snapshot: detected once at startup in the background; never re-detected from Home
    let snap = crate::hardware::manager::snapshot();
    let assign = crate::hardware::selector::select(&snap, &settings.hw);
    let gpus: Vec<Value> = snap.gpus.iter().filter(|g| g.available).map(|g| json!({
        "name": g.name, "vendor": g.vendor, "kind": g.kind, "vramMiB": if g.dedicated_vram_mib > 0 { Some(g.dedicated_vram_mib) } else { None },
        "sharedMiB": if g.shared_system_mib > 0 { Some(g.shared_system_mib) } else { None }, "cuda": g.cuda_index.is_some(),
    })).collect();
    // last full environment check (診斷 → 環境醫生), from the database — not re-run here
    let last_checks: Value = {
        let c = conn(db);
        let mut st = c.prepare("SELECT id, status, ts, detail_json FROM env_checks e WHERE ts = (SELECT MAX(ts) FROM env_checks WHERE id = e.id) AND id IN ('cosy.venv','cosy.model','whisper.model','browser.chs','ffmpeg.present','ffmpeg.hwenc','node')").ok();
        let rows: Vec<Value> = st
            .as_mut()
            .and_then(|s| s.query_map([], |r| Ok(json!({"id": r.get::<_, String>(0)?, "status": r.get::<_, String>(1)?, "ts": r.get::<_, String>(2)?, "detail": serde_json::from_str::<Value>(&r.get::<_, String>(3)?).ok().and_then(|d| d["detail"].as_str().map(String::from))}))).ok().map(|m| m.flatten().collect()))
            .unwrap_or_default();
        Value::Array(rows)
    };
    let voice = project_root.map(|root| {
        let py = crate::doctor::cosy_python(root, &settings);
        let md = root.join(crate::platform::native("tools/CosyVoice/pretrained_models/Fun-CosyVoice3-0.5B"));
        let model_ok = ["cosyvoice3.yaml", "llm.pt", "flow.pt", "hift.pt"].iter().all(|f| md.join(f).exists());
        let whisper = root.join(crate::platform::native("tools/CosyVoice/pretrained_models/whisper/large-v3-turbo/model.bin")).exists();
        let reference = root.join(crate::platform::native("tools/CosyVoice/reference/reference.wav")).exists();
        json!({"engine": "CosyVoice 3", "python": py.exists(), "model": model_ok, "whisper": whisper, "reference": reference,
               "device": assign.ai.target, "deviceReason": assign.ai.reason})
    });
    let render = project_root.map(|root| {
        // the last measured WebGL / encoder result of this project (written by gpu-check.mjs / render.mjs)
        let gc: Value = std::fs::read_to_string(root.join(crate::platform::native("out/gpu-check.json"))).ok().and_then(|s| serde_json::from_str(&s).ok()).unwrap_or(Value::Null);
        json!({"browser": crate::doctor::chs_path(root).exists(),
               "webgl": gc["webgl_angle"]["renderer"], "webglBackend": gc["webgl_angle"]["backend"], "measuredAt": gc["webglTime"],
               "encoder": gc["encoder"]["selected"], "encoderHardware": gc["encoder"]["hardware"],
               "target": assign.render.target, "targetReason": assign.render.reason})
    });
    json!({
        "os": crate::platform::OS, "arch": crate::platform::ARCH,
        "gpus": gpus, "detectError": snap.error, "detectedAt": snap.detected_at,
        "cuda": {"available": snap.cuda.available, "driver": snap.cuda.driver_version},
        "assignment": {"render": assign.render, "ai": assign.ai, "encoder": assign.encoder},
        "voice": voice, "render": render, "lastChecks": last_checks,
        "gpuLease": crate::gpulock::status(), "queue": q.status(),
    })
}

/// Everything Home shows, in one call.
pub fn status(db: &Db, q: &Queue, ap: &Autopilot, project_id: Option<&str>) -> Result<Value, String> {
    let root = project_id.and_then(|id| db::project_get(&conn(db), id).ok()).map(|p| std::path::PathBuf::from(p.root_path)).filter(|p| p.is_dir());
    let mut v = projects(db, ap)?;
    v["environment"] = environment(db, q, root.as_deref());
    v["languages"] = serde_json::to_value(crate::lang::all()).unwrap_or(Value::Null);
    Ok(v)
}

#[cfg(test)]
mod tests {
    #[test]
    fn home_reads_are_cheap_and_never_probe() {
        // structural guard: Home must not start probes, Python, GPU queries or jobs
        let src = include_str!("home.rs");
        let code = src.split("#[cfg(test)]").next().unwrap();
        for banned in ["redetect(", "run_all(", "util::run(", "Command::new", "enqueue(", "nvidia-smi", "gpu-check.mjs --"] {
            assert!(!code.contains(banned), "home.rs must not call {banned}");
        }
        let _ = super::ACTIVE;
    }
}
