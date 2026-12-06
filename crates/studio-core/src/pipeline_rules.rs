// Which files of `pipeline/` a Studio build carries. Included (`include!`) by build.rs and by pipeline_sync.rs, so
// the build script and the runtime (and its tests) use one table. No `use` lines here: std paths are spelled out.
//
// Three classes:
//   text  — embedded in the exe, synced into every project and worktree, committed (one revertable commit);
//   asset — large binaries, shipped in the asset pack (`pikara-assets.pak`), synced by SHA-256, never committed
//           unless the project already tracks that path in git;
//   none  — not managed by Studio (the project's own content, development tools, per-project user libraries).

/// `scripts/` entries deliberately not shipped (development tools, tests, benchmarks, experiments).
pub const NOT_SHIPPED_PREFIXES: &[&str] = &["test_", "bench_", "exp_"];
pub const NOT_SHIPPED: &[&str] = &[
    "cosy_ab_report.py",
    "cosy_variants.py",
    "voice_speed_ab.py",
    "voice_ab.py",
    "voice_ab_texts.json",
    "voice_flow_ab.py",
    "voice_flow_listen.py",
    "bgm_abc.py",
    "tts_cli_cosy.py",
    "tts_profile.py",
    "finalize.sh",
    "ui_tour_capture.ps1",
];

/// Directories whose text files are embedded recursively.
pub const TEXT_DIRS: &[&str] = &["src/engine3d", "src/diagnostics", "assets3d", "assets_audio", "docs"];
/// Single text files outside those directories (asset indexes: small, diff-able, committed with the project).
pub const TEXT_FILES: &[&str] = &["public/assets/models/manifest.json", "public/assets/library/library.json"];
/// Directories that go into the asset pack (recursively).
pub const ASSET_DIRS: &[&str] = &["public/assets/models", "public/assets/hdri", "public/assets/library"];
/// Never shipped and never touched in a project: the user's own audio library.
pub const USER_PATHS: &[&str] = &["public/assets/library/user/", "public/assets/library/library.user.json"];
/// File / folder names skipped everywhere (generated, machine-specific).
pub const SKIP_NAMES: &[&str] = &["__pycache__", ".DS_Store", "Thumbs.db", "desktop.ini", ".gitkeep"];
pub const SKIP_SUFFIXES: &[&str] = &[".pyc", ".pyo", ".blend1", ".tmp", ".studio-tmp", ".part"];

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub enum Class {
    Text,
    Asset,
    None,
}

/// Class of a pipeline-relative path (`/` separators).
pub fn classify(rel: &str) -> Class {
    let name = rel.rsplit('/').next().unwrap_or(rel);
    if rel.split('/').any(|seg| SKIP_NAMES.contains(&seg)) || SKIP_SUFFIXES.iter().any(|s| name.ends_with(s)) {
        return Class::None;
    }
    if USER_PATHS.iter().any(|u| rel == *u || (u.ends_with('/') && rel.starts_with(u))) {
        return Class::None;
    }
    if let Some(script) = rel.strip_prefix("scripts/") {
        // only the files directly in scripts/ (no sub-folders)
        if script.contains('/') || NOT_SHIPPED.contains(&script) || NOT_SHIPPED_PREFIXES.iter().any(|p| script.starts_with(p)) {
            return Class::None;
        }
        return Class::Text;
    }
    if TEXT_FILES.contains(&rel) {
        return Class::Text;
    }
    if TEXT_DIRS.iter().any(|d| rel.starts_with(d) && rel[d.len()..].starts_with('/')) {
        return Class::Text;
    }
    if ASSET_DIRS.iter().any(|d| rel.starts_with(d) && rel[d.len()..].starts_with('/')) {
        return Class::Asset;
    }
    Class::None
}

/// Top-level pipeline folders that can contain managed files (what a walk has to visit).
pub const WALK_ROOTS: &[&str] = &["scripts", "src/engine3d", "src/diagnostics", "assets3d", "assets_audio", "docs", "public/assets/models", "public/assets/hdri", "public/assets/library"];

/// Every managed file under `pipeline`, sorted: (relative path with `/`, class).
pub fn walk_managed(pipeline: &std::path::Path) -> Vec<(String, Class)> {
    fn walk(dir: &std::path::Path, rel: &str, out: &mut Vec<(String, Class)>) {
        let Ok(rd) = std::fs::read_dir(dir) else { return };
        for e in rd.flatten() {
            let name = e.file_name().to_string_lossy().to_string();
            let r = format!("{rel}/{name}");
            let p = e.path();
            if p.is_dir() {
                if !SKIP_NAMES.contains(&name.as_str()) {
                    walk(&p, &r, out);
                }
            } else {
                let c = classify(&r);
                if c != Class::None {
                    out.push((r, c));
                }
            }
        }
    }
    let mut out = vec![];
    for root in WALK_ROOTS {
        walk(&pipeline.join(root), root, &mut out);
    }
    out.sort();
    out.dedup();
    out
}
