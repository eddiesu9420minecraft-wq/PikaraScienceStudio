//! Git worktree / filesystem operations: checkpoints, prepare, deliver (merge outputs into the project), cleanup.

use super::*;

// ------------------------------------------------------------------ git / filesystem

pub(crate) fn checkpoint(wt: &Path, msg: &str) -> Option<String> {
    let _ = git(wt, &["add", "-A"]);
    let staged = git(wt, &["diff", "--cached", "--quiet"]).map(|o| !o.ok()).unwrap_or(false);
    if staged {
        let _ = studio_commit(wt, msg);
    }
    git(wt, &["rev-parse", "--short", "HEAD"]).ok().filter(|o| o.ok()).map(|o| o.stdout.trim().to_string())
}

pub(crate) fn studio_commit(dir: &Path, msg: &str) -> Result<crate::util::RunOut, String> {
    crate::util::run_env(
        "git",
        &["commit", "-q", "-m", msg],
        Some(dir),
        &[("GIT_AUTHOR_NAME", "Pikara Studio (Auto)"), ("GIT_AUTHOR_EMAIL", "studio@pikara.local"), ("GIT_COMMITTER_NAME", "Pikara Studio"), ("GIT_COMMITTER_EMAIL", "studio@pikara.local")],
        Duration::from_secs(120),
    )
}

/// Paths inside a worktree that are linked (directory junctions) to the main project instead of copied.
pub(crate) const LINKS: [&str; 2] = ["node_modules", "tools/CosyVoice"];

pub(crate) fn prepare_worktree(root: &Path, wid: &str, branch: &str) -> Result<String, String> {
    let wt = worktree_dir(root, wid);
    crate::claude::ensure_excluded(root)?;
    let dirty = gitops::status(root).dirty;
    // the production runs the scripts committed in its worktree: bring them up to this build's pipeline first
    // (main project before branching; an existing worktree that is resumed after a Studio update in place)
    let synced = if !wt.join(".git").exists() {
        let s = crate::pipeline_sync::sync(root, true, false, true);
        let o = git(root, &["worktree", "add", "--quiet", &wt.to_string_lossy(), "-b", branch, "HEAD"])?;
        if !o.ok() {
            return Err(format!("建立工作樹失敗：{}", o.combined()));
        }
        s
    } else {
        crate::pipeline_sync::sync(&wt, true, false, true)
    };
    let synced = match synced {
        Ok(v) => crate::pipeline_sync::summary(&v),
        Err(e) => format!("管線腳本沒有更新：{e}"),
    };
    let mut linked = vec![];
    for rel in LINKS.map(crate::platform::native) {
        let target = root.join(&rel);
        let link = wt.join(&rel);
        if target.exists() && !link.exists() {
            if let Some(par) = link.parent() {
                std::fs::create_dir_all(par).map_err(|e| e.to_string())?;
            }
            crate::platform::link_dir(&link, &target).map_err(|e| format!("無法建立目錄連結 {rel}：{e}"))?;
            linked.push(rel);
        }
    }
    // the project Skill tells Claude how the pipeline works; new projects may not have it committed
    let skill = wt.join(crate::platform::native(crate::claude::SKILL_REL));
    if !skill.exists() {
        crate::claude::install_skill(&wt, false)?;
        linked.push("（已安裝 pikara-video Skill）".to_string());
    }
    // ignored files the pipeline needs (fonts etc.): copy
    let mut copied = 0;
    if let Ok(o) = git(root, &["ls-files", "--others", "--ignored", "--exclude-standard", "--", "public/fonts"]) {
        for f in o.stdout.lines().filter(|l| !l.trim().is_empty()) {
            let (a, b) = (root.join(f), wt.join(f));
            if a.is_file() && !b.exists() {
                if let Some(par) = b.parent() {
                    let _ = std::fs::create_dir_all(par);
                }
                if std::fs::hard_link(&a, &b).or_else(|_| std::fs::copy(&a, &b).map(|_| ())).is_ok() {
                    copied += 1;
                }
            }
        }
    }
    Ok(format!(
        "工作樹 {}（分支 {branch}）；{synced}；連結 {}；複製 {copied} 個被忽略的資源檔{}",
        clean_path(&wt),
        if linked.is_empty() { "無".into() } else { linked.join("、") },
        if dirty.is_empty() { String::new() } else { format!("。注意：專案有 {} 個未提交的修改，自動製作使用最後一次提交的版本", dirty.len()) }
    ))
}

/// Remove junctions first (so nothing is deleted through them), then the worktree, then (optionally) the branch.
pub fn remove_worktree(root: &Path, wid: &str, delete_branch: bool) -> Result<(), String> {
    let wt = worktree_dir(root, wid);
    crate::assets::unlink_all(&wt); // public/user/<ep> material junctions (the material itself stays)
    for rel in LINKS.map(crate::platform::native) {
        let l = wt.join(rel);
        if std::fs::symlink_metadata(&l).is_ok() {
            // removes the link itself, never the target's contents
            crate::platform::unlink_dir(&l).map_err(|e| format!("無法移除目錄連結 {}：{e}", clean_path(&l)))?;
        }
    }
    if wt.exists() {
        let _ = git(root, &["worktree", "remove", "--force", &wt.to_string_lossy()]);
    }
    if wt.exists() {
        std::fs::remove_dir_all(&wt).map_err(|e| format!("無法刪除 {}：{e}", clean_path(&wt)))?;
    }
    let _ = git(root, &["worktree", "prune"]);
    if delete_branch {
        let o = git(root, &["for-each-ref", "--format=%(refname:short)", "refs/heads/studio/auto/"])?;
        for b in o.stdout.lines().filter(|b| b.ends_with(&wid.trim_start_matches("auto-").to_string())) {
            let _ = git(root, &["branch", "-D", b]);
        }
    }
    Ok(())
}

/// Write the episode's narration into `<video>/script/` (JSON + readable Markdown).
pub(crate) fn write_script_files(src_root: &Path, dst: &Path, ep: &str, cn_tree: bool) {
    let _ = std::fs::create_dir_all(dst);
    for (loc, suffix) in [("zh-TW", ""), ("zh-CN", "_zh-CN")] {
        if loc == "zh-CN" && !cn_tree {
            continue;
        }
        let Ok(r) = crate::narration::read(src_root, loc) else { continue };
        let seq = &r["doc"]["sequences"][ep];
        if seq.is_null() {
            continue;
        }
        let _ = std::fs::write(dst.join(format!("{}{suffix}.narration.json", ep_upper(ep))), serde_json::to_string_pretty(seq).unwrap_or_default());
        let mut md = format!("# {} {}\n\n", ep_upper(ep), seq["title"].as_str().unwrap_or(""));
        for sc in seq["scenes"].as_array().cloned().unwrap_or_default() {
            md.push_str(&format!("## {} {}\n\n", sc["id"].as_str().unwrap_or(""), sc["title"].as_str().unwrap_or("")));
            for l in sc["lines"].as_array().cloned().unwrap_or_default() {
                md.push_str(&format!("- {}\n", l["subtitle"].as_str().unwrap_or("")));
            }
            md.push('\n');
        }
        let _ = std::fs::write(dst.join(format!("{}{suffix}.md", ep_upper(ep))), md);
    }
}

/// Link (or copy) files of `from` whose names pass `keep` into `to`.
pub(crate) fn link_files(from: &Path, to: &Path, keep: &dyn Fn(&str) -> bool) -> usize {
    let Ok(rd) = std::fs::read_dir(from) else { return 0 };
    let _ = std::fs::create_dir_all(to);
    let mut n = 0;
    for e in rd.flatten() {
        let name = e.file_name().to_string_lossy().to_string();
        if !e.path().is_file() || !keep(&name) {
            continue;
        }
        let dst = to.join(&name);
        if dst.exists() {
            continue;
        }
        if std::fs::hard_link(e.path(), &dst).or_else(|_| std::fs::copy(e.path(), &dst).map(|_| ())).is_ok() {
            n += 1;
        }
    }
    n
}

/// Delivery (v0.2.1 layout). Every output goes into the video's own folder (`projects/EP07/…`, see layout.rs):
/// output/ (.mp4), subtitles/, thumbnail/, docs/ (sources, upload text, QA), script/, scenes/ (key frames), voice/.
/// Formal episodes: text files are committed in the worktree under `projects/EP07/` and the branch is merged
/// (`--no-ff`, episode-aware conflict resolution); videos, stills and voice are moved / linked (git-ignored).
/// Sandbox tests (TEST numbers): everything is copied to `sandbox/TEST001/`; nothing is merged into the project.
/// Never overwrites a different existing file.
pub(crate) fn deliver(root: &Path, wt: &Path, p: &Production) -> Result<(Vec<String>, bool, String), String> {
    let E = ep_upper(&p.episode);
    let sandbox = crate::layout::is_test(&p.episode);
    let vrel = crate::layout::video_rel(&p.episode);
    let re = Regex::new(&format!(r"^{E}(_.*)?\.(mp4|srt|png|md)$")).unwrap();
    let cn_tree = content::wants_cn(&p.config);
    // 1. sort the worktree's outputs into the video folder (inside the worktree)
    let wv = wt.join(vrel.replace('/', crate::platform::SEP));
    for s in crate::layout::SUBDIRS {
        let _ = std::fs::create_dir_all(wv.join(s));
    }
    for e in std::fs::read_dir(wt).map_err(|e| e.to_string())?.flatten() {
        let name = e.file_name().to_string_lossy().to_string();
        if !e.path().is_file() || !re.is_match(&name) {
            continue;
        }
        let dst = wv.join(crate::layout::subdir_for(&name)).join(&name);
        if !dst.exists() {
            std::fs::rename(e.path(), &dst).or_else(|_| std::fs::copy(e.path(), &dst).map(|_| ())).map_err(|x| format!("整理 {name} 失敗：{x}"))?;
        } else {
            let _ = std::fs::remove_file(e.path());
        }
    }
    // Every finished video of this episode in the worktree's video folder. This used to be "the videos this run moved
    // out of the worktree root": when an earlier step, or an earlier delivery attempt that stopped later, had already
    // sorted the video into <video folder>/output, the list was empty, nothing reached the project, and every retry
    // failed the same way with「output 沒有影片」(EP20, 2026-12-03).
    let videos = sorted_videos(&wv.join("output"), &re);
    write_script_files(wt, &wv.join("script"), &p.episode, cn_tree);
    let _ = std::fs::copy(wt.join("out/auto/BRIEF.md"), wv.join("BRIEF.md"));
    if wt.join("out/auto/ASSETS.md").exists() {
        let _ = std::fs::copy(wt.join("out/auto/ASSETS.md"), wv.join("docs").join(format!("{E}_ASSETS.md")));
    }
    let _ = link_files(&wt.join("out/qa"), &wv.join("docs").join("qa"), &|n| n.starts_with(&E));
    let _ = std::fs::write(
        wv.join("production.json"),
        serde_json::to_string_pretty(&json!({"id": p.id, "episode": p.episode, "topic": p.config.topic, "mode": content::mode(&p.config), "language": content::lang(&p.config), "createdAt": p.created_at, "sandbox": sandbox, "warnings": p.warnings})).unwrap_or_default(),
    );
    // stills / voice: binary, git-ignored — linked straight into the project's video folder below
    let rv = root.join(vrel.replace('/', crate::platform::SEP));
    let voice_dirs: Vec<PathBuf> = ["public/assets/audio/voiceover_cosy", "public/assets/audio/voiceover_cosy_cn"].iter().map(|d| wt.join(d).join(&p.episode)).filter(|d| d.exists()).collect();
    let link_binaries = |rv: &Path| {
        let _ = link_files(&wt.join("out/stills"), &rv.join("scenes"), &|n| n.starts_with(&E));
        for d in &voice_dirs {
            let to = if d.to_string_lossy().contains("voiceover_cosy_cn") { rv.join("voice").join("zh-CN") } else { rv.join("voice") };
            let _ = link_files(d, &to, &|n| n.ends_with(".mp3") || n.ends_with(".wav") || n.ends_with(".json"));
            // narration flow copies (voice_flow.py) — what the timeline actually played
            let _ = link_files(&d.join("_flow"), &to.join("_flow"), &|n| n.ends_with(".wav"));
        }
    };
    if sandbox {
        // copy the whole video folder; the project's source tree is not touched
        let n = copy_tree(&wv, &rv)?;
        link_binaries(&rv);
        let all = verified_outputs(root, &vrel, p)?;
        return Ok((all.clone(), true, format!("Sandbox 測試完成（不合併到專案、不佔用正式集數）：{n} 個檔案已放到 {vrel}/；成品：{}", all.join("、"))));
    }
    // 2. formal: videos to the project's video folder (ignored by git), then commit + merge the text outputs
    for name in &videos {
        deliver_video(&wv.join("output").join(name), &rv.join("output").join(name), &format!("{vrel}/output/{name}"))?;
    }
    link_binaries(&rv);
    checkpoint(wt, &format!("auto({E}): 交付 {}", p.config.topic.chars().take(40).collect::<String>()));
    let br = p.branch.clone().ok_or("沒有分支")?;
    // files the branch adds under the video folder that already exist untracked in the project (an interrupted
    // earlier delivery, BRIEF.md written at start): identical → remove so the merge can bring them; different → stop
    if let Ok(o) = git(root, &["diff", "--name-only", "--diff-filter=A", &format!("HEAD...{br}"), "--", &vrel]) {
        for f in o.stdout.lines().map(|l| l.trim()).filter(|l| !l.is_empty()) {
            let (a, b) = (wt.join(f.replace('/', crate::platform::SEP)), root.join(f.replace('/', crate::platform::SEP)));
            if b.is_file() {
                let same = std::fs::read(&a).ok().zip(std::fs::read(&b).ok()).map(|(x, y)| x == y).unwrap_or(false);
                if same || f.ends_with("BRIEF.md") || f.ends_with("production.json") {
                    let _ = std::fs::remove_file(&b);
                } else {
                    return Err(format!("專案已經有 {f}，內容不同，不會覆寫。請改名或移走後按「繼續」。"));
                }
            }
        }
    }
    let o = crate::util::run_env(
        "git",
        &["merge", "--no-ff", "--no-edit", "-m", &format!("Studio 自動製作 {E}：{}", p.config.topic.chars().take(60).collect::<String>()), &br],
        Some(root),
        &[("GIT_AUTHOR_NAME", "Pikara Studio (Auto)"), ("GIT_AUTHOR_EMAIL", "studio@pikara.local"), ("GIT_COMMITTER_NAME", "Pikara Studio"), ("GIT_COMMITTER_EMAIL", "studio@pikara.local")],
        Duration::from_secs(300),
    )?;
    let merged_ok = o.ok() || resolve_episode_conflicts(root, &p.episode).unwrap_or(false);
    if !merged_ok {
        let _ = git(root, &["merge", "--abort"]);
        // the project has no branch files: copy the video folder so the user still gets everything
        let _ = copy_tree(&wv, &rv);
        return Ok((
            verified_outputs(root, &vrel, p)?,
            false,
            format!(
                "成品已放到 {vrel}/，但原始碼無法自動合併（專案在製作期間有其他修改）：{}\n分支 {br} 與工作樹保留；請在「提示詞」頁的工作樹清單檢視差異後手動合併，或解決衝突後按「繼續」。",
                first_line(&o.combined())
            ),
        ));
    }
    // imported material stays usable for re-renders in the project itself
    if !p.config.assets.is_empty() {
        let _ = crate::assets::link(root, &p.episode, &rv.join("assets"));
    }
    let all = verified_outputs(root, &vrel, p)?;
    Ok((all.clone(), true, format!("已合併 {br}，成品在 {vrel}/：{}", all.join("、"))))
}

/// The episode's finished videos in a video folder's `output` (sorted; only names matching the episode pattern).
pub(crate) fn sorted_videos(output: &Path, re: &Regex) -> Vec<String> {
    let mut v: Vec<String> = std::fs::read_dir(output)
        .into_iter()
        .flatten()
        .flatten()
        .filter(|e| e.path().is_file())
        .map(|e| e.file_name().to_string_lossy().to_string())
        .filter(|n| n.to_ascii_lowercase().ends_with(".mp4") && re.is_match(n))
        .collect();
    v.sort();
    v
}

/// Put one finished video (`a`, in the worktree) into the project (`b`). Safe to repeat:
/// - already in the project and the worktree copy is gone (an earlier attempt delivered it) → nothing to do;
/// - in both places with the same size → nothing to do; a different size is never overwritten;
/// - only in the worktree → hard link (same volume: instant, no extra space) or copy to `<name>.part` and rename,
///   so the project never shows a half-written video. The worktree's file stays where it is: a later step that fails
///   cannot lose the video, and the next attempt finds the same state.
pub(crate) fn deliver_video(a: &Path, b: &Path, label: &str) -> Result<&'static str, String> {
    let size = |p: &Path| std::fs::metadata(p).ok().filter(|m| m.is_file()).map(|m| m.len());
    match (size(a), size(b)) {
        (None, None) => Err(format!("找不到要交付的影片 {label}（工作樹與專案都沒有）")),
        (None, Some(_)) => Ok("already-delivered"),
        (Some(x), Some(y)) if x == y => Ok("already-delivered"),
        (Some(_), Some(_)) => Err(format!("專案已經有 {label}，內容不同，不會覆寫。請改名或移走後按「繼續」。")),
        (Some(x), None) => {
            if let Some(d) = b.parent() {
                std::fs::create_dir_all(d).map_err(|e| format!("無法建立 {}：{e}", d.display()))?;
            }
            if std::fs::hard_link(a, b).is_ok() {
                return Ok("linked");
            }
            let part = b.with_file_name(format!("{}.part", b.file_name().map(|n| n.to_string_lossy().to_string()).unwrap_or_default()));
            let copied = std::fs::copy(a, &part).map_err(|e| format!("複製 {label} 失敗：{e}"));
            match copied {
                Ok(n) if n == x => std::fs::rename(&part, b).map(|_| "copied").map_err(|e| format!("交付 {label} 失敗：{e}")),
                Ok(n) => {
                    let _ = std::fs::remove_file(&part);
                    Err(format!("複製 {label} 不完整（{n}／{x} 位元組），請確認磁碟空間後按「繼續」。"))
                }
                Err(e) => {
                    let _ = std::fs::remove_file(&part);
                    Err(e)
                }
            }
        }
    }
}

#[cfg(test)]
mod deliver_video_tests {
    use super::*;

    fn tmp(name: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("pikara-deliver-{name}-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir_all(&d).unwrap();
        d
    }

    #[test]
    fn videos_already_sorted_into_the_video_folder_are_found() {
        let d = tmp("sorted");
        let out = d.join("projects/EP20/output");
        std::fs::create_dir_all(&out).unwrap();
        for n in ["EP20_Bilibili_zh-CN.mp4", "EP20_Final.mp4", "EP21_Final.mp4", "EP20_notes.txt", "EP20_Final.mp4.part"] {
            std::fs::write(out.join(n), b"x").unwrap();
        }
        let re = Regex::new(r"^EP20(_.*)?\.(mp4|srt|png|md)$").unwrap();
        assert_eq!(sorted_videos(&out, &re), ["EP20_Bilibili_zh-CN.mp4", "EP20_Final.mp4"]);
        assert!(sorted_videos(&d.join("missing"), &re).is_empty());
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn delivering_a_video_is_idempotent_and_never_destroys_anything() {
        let d = tmp("idem");
        let (a, b) = (d.join("wt/output/EP20_Final.mp4"), d.join("project/output/EP20_Final.mp4"));
        std::fs::create_dir_all(a.parent().unwrap()).unwrap();
        std::fs::write(&a, b"video bytes").unwrap();
        // first delivery: the project gets it, the worktree keeps its copy
        assert!(["linked", "copied"].contains(&deliver_video(&a, &b, "x").unwrap()));
        assert_eq!(std::fs::read(&b).unwrap(), b"video bytes");
        assert!(a.is_file() && !b.with_file_name("EP20_Final.mp4.part").exists());
        // retry with both present, and retry after the worktree copy is gone (old versions moved it): both fine
        assert_eq!(deliver_video(&a, &b, "x").unwrap(), "already-delivered");
        std::fs::remove_file(&a).unwrap();
        assert_eq!(deliver_video(&a, &b, "x").unwrap(), "already-delivered");
        assert_eq!(std::fs::read(&b).unwrap(), b"video bytes");
        // a different video already in the project is never overwritten
        std::fs::write(&a, b"another, longer render").unwrap();
        assert!(deliver_video(&a, &b, "x").unwrap_err().contains("不會覆寫"));
        assert_eq!(std::fs::read(&b).unwrap(), b"video bytes");
        // nothing anywhere → a clear error instead of a silent success
        let (c, e) = (d.join("wt/output/none.mp4"), d.join("project/output/none.mp4"));
        assert!(deliver_video(&c, &e, "x").unwrap_err().contains("找不到"));
        let _ = std::fs::remove_dir_all(&d);
    }
}

/// The delivered files, after checking they are really there and usable — a production is only marked done when
/// this passes: at least one video, every video readable by ffprobe with a video stream and a duration, no empty
/// file, and the thumbnail / publish metadata the production was asked for.
pub(crate) fn verified_outputs(root: &Path, vrel: &str, p: &Production) -> Result<Vec<String>, String> {
    let mut all = list_outputs(root, vrel);
    all.sort();
    let abs = |f: &str| crate::project::resolve_in_project(root, f);
    let mut bad = vec![];
    for f in &all {
        let size = std::fs::metadata(abs(f)).map(|m| m.len()).unwrap_or(0);
        if size == 0 {
            bad.push(format!("{f}（空檔案）"));
        }
    }
    let videos: Vec<&String> = all.iter().filter(|f| f.to_ascii_lowercase().ends_with(".mp4")).collect();
    if videos.is_empty() {
        bad.push(format!("{vrel}/output 沒有影片"));
    }
    if crate::util::tool("ffprobe").is_some() {
        for f in &videos {
            let pr = crate::project::ffprobe(&abs(f));
            let ok = pr.as_ref().is_some_and(|v| v["width"].as_u64().unwrap_or(0) > 0 && v["durationS"].as_f64().unwrap_or(0.0) > 1.0);
            if !ok {
                bad.push(format!("{f}（ffprobe 讀不到有效的影像或長度）"));
            }
        }
    }
    let has = |suffix: &str| all.iter().any(|f| f.to_ascii_lowercase().ends_with(suffix));
    if p.config.thumbnail && !has("thumbnail.png") {
        bad.push("封面（*_Thumbnail.png）".into());
    }
    if p.config.publish_info && !has("_publish_metadata.md") {
        bad.push("上架資訊（*_PUBLISH_METADATA.md）".into());
    }
    if bad.is_empty() {
        Ok(all)
    } else {
        Err(format!("交付檢查失敗，不會標記為完成：{}。檔案保留在 {vrel}/，修正後按「繼續」。", bad.join("、")))
    }
}

/// Copy a folder tree (files that already exist with the same size are skipped; different ones are not overwritten).
pub(crate) fn copy_tree(a: &Path, b: &Path) -> Result<usize, String> {
    let mut n = 0;
    std::fs::create_dir_all(b).map_err(|e| e.to_string())?;
    for e in std::fs::read_dir(a).map_err(|e| e.to_string())?.flatten() {
        let (pa, pb) = (e.path(), b.join(e.file_name()));
        if pa.is_dir() {
            n += copy_tree(&pa, &pb)?;
        } else if !pb.exists() {
            std::fs::copy(&pa, &pb).map_err(|x| format!("複製 {} 失敗：{x}", clean_path(&pa)))?;
            n += 1;
        }
    }
    Ok(n)
}

/// Finished files of a video folder (relative to the project root): videos, subtitles, thumbnails, docs.
pub(crate) fn list_outputs(root: &Path, vrel: &str) -> Vec<String> {
    let mut out = vec![];
    for s in ["output", "subtitles", "thumbnail", "docs"] {
        if let Ok(rd) = std::fs::read_dir(root.join(vrel.replace('/', crate::platform::SEP)).join(s)) {
            for e in rd.flatten() {
                if e.path().is_file() {
                    out.push(format!("{vrel}/{s}/{}", e.file_name().to_string_lossy()));
                }
            }
        }
    }
    out
}

/// Episode-aware conflict resolution for a merge in progress. Productions add a new key (`sequences.<ep>` in
/// narration.json, `<ep>` in timeline.generated.json, an entry in registry.ts); when the project gained another
/// episode meanwhile, git reports a textual conflict. Take the project's version and add this episode's entry.
/// Returns Ok(true) when every conflict was resolved and the merge commit was made.
pub(crate) fn resolve_episode_conflicts(root: &Path, ep: &str) -> Result<bool, String> {
    let o = git(root, &["diff", "--name-only", "--diff-filter=U"])?;
    let files: Vec<String> = o.stdout.lines().map(|l| l.trim().replace('\\', "/")).filter(|l| !l.is_empty()).collect();
    if files.is_empty() {
        return Ok(false);
    }
    let show = |stage: u8, f: &str| git(root, &["show", &format!(":{stage}:{f}")]).ok().filter(|o| o.ok()).map(|o| o.stdout);
    for f in &files {
        let resolved: String = match f.as_str() {
            "src/data/narration.json" | "src_cn/data/narration.json" | "src/data/timeline.generated.json" | "src_cn/data/timeline.generated.json" => {
                let (Some(ours), Some(theirs)) = (show(2, f), show(3, f)) else { return Ok(false) };
                let mut o: Value = serde_json::from_str(&ours).map_err(|e| e.to_string())?;
                let t: Value = serde_json::from_str(&theirs).map_err(|e| e.to_string())?;
                let base = show(1, f).and_then(|b| serde_json::from_str::<Value>(&b).ok());
                let (o_map, t_map, b_map) = if f.ends_with("narration.json") {
                    (o.get_mut("sequences"), t.get("sequences"), base.as_ref().and_then(|b| b.get("sequences")))
                } else {
                    (Some(&mut o), Some(&t), base.as_ref())
                };
                let (Some(o_map), Some(t_map)) = (o_map.and_then(|v| v.as_object_mut()), t_map.and_then(|v| v.as_object())) else { return Ok(false) };
                // only safe when the branch changed nothing but its own episode
                for (k, v) in t_map {
                    let base_v = b_map.and_then(|b| b.get(k));
                    if k != ep && base_v != Some(v) {
                        return Ok(false);
                    }
                }
                match t_map.get(ep) {
                    Some(v) => {
                        o_map.insert(ep.to_string(), v.clone());
                    }
                    None => return Ok(false),
                }
                crate::narration::serialize_like(&o, &ours)?
            }
            "src/episode/registry.ts" | "src_cn/episode/registry.ts" => {
                // imports + CUSTOM_ACTS entries are line additions on both sides: union merge keeps both
                let dir = std::env::temp_dir().join(format!("pikara-merge-{}", uuid::Uuid::new_v4()));
                std::fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
                let mut paths = vec![];
                for (i, st) in [2u8, 1, 3].iter().enumerate() {
                    let pth = dir.join(format!("{i}.ts"));
                    std::fs::write(&pth, show(*st, f).unwrap_or_default()).map_err(|e| e.to_string())?;
                    paths.push(pth.to_string_lossy().to_string());
                }
                let r = git(root, &["merge-file", "-p", "--union", &paths[0], &paths[1], &paths[2]])?;
                let _ = std::fs::remove_dir_all(&dir);
                if r.stdout.is_empty() {
                    return Ok(false);
                }
                r.stdout
            }
            _ => return Ok(false),
        };
        std::fs::write(root.join(f), resolved).map_err(|e| e.to_string())?;
        git(root, &["add", "--", f])?;
    }
    let c = crate::util::run_env(
        "git",
        &["commit", "--no-edit", "-q"],
        Some(root),
        &[("GIT_AUTHOR_NAME", "Pikara Studio (Auto)"), ("GIT_AUTHOR_EMAIL", "studio@pikara.local"), ("GIT_COMMITTER_NAME", "Pikara Studio"), ("GIT_COMMITTER_EMAIL", "studio@pikara.local")],
        Duration::from_secs(120),
    )?;
    Ok(c.ok())
}
