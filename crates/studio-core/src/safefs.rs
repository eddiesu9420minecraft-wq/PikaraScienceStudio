//! File operations of the pipeline sync that must never damage or escape a project.
//!
//! Two guarantees:
//!
//! 1. **Atomic replacement.** A file is written to `<name>.studio-tmp` in the same folder, flushed to disk, and then
//!    renamed over the destination in one step. The destination is never deleted first, so at every instant it holds
//!    either the complete old content or the complete new content — a crash, a power cut or a killed process cannot
//!    leave it missing or half-written. `std::fs::rename` is the replacement primitive of each platform:
//!    POSIX `rename(2)` on Linux / macOS, and on Windows `SetFileInformationByHandle(FileRenameInfoEx)` with
//!    POSIX semantics (falling back to `MoveFileExW(MOVEFILE_REPLACE_EXISTING)` on older systems).
//!
//! 2. **Path boundary.** Every path written, replaced, backed up or removed is derived from a project root and a
//!    relative path, and is refused when the relative path could leave the root (`..`, absolute paths, drive
//!    letters, backslashes) or when any existing component below the root is a symbolic link or a Windows reparse
//!    point (junction, directory symlink, mount point). Studio does not write *through* links: the target of a link
//!    may be outside the project (a production worktree links `node_modules` and `tools/CosyVoice` to the main
//!    project on purpose).
//!
//! The temporary file keeps a visible, descriptive name next to its destination; nothing here is hidden.
use crate::util::clean_path;
use std::io::Write;
use std::path::{Path, PathBuf};

pub const TMP_SUFFIX: &str = ".studio-tmp";

/// Syntactic check of a pipeline-relative path (`/` separators): no way to name something outside the root.
pub fn check_rel(rel: &str) -> Result<(), String> {
    let bad = |why: &str| Err(format!("不安全的路徑「{rel}」：{why}"));
    if rel.is_empty() {
        return bad("是空的");
    }
    if rel.contains('\0') || rel.contains('\\') || rel.contains(':') {
        return bad("含有反斜線、冒號或控制字元");
    }
    if rel.starts_with('/') || rel.ends_with('/') {
        return bad("不是相對的檔案路徑");
    }
    for seg in rel.split('/') {
        if seg.is_empty() || seg == "." || seg == ".." {
            return bad("含有空白或「.」「..」的路徑段");
        }
        // Windows strips trailing dots and spaces: "x." and "x" would be the same file
        if seg.ends_with('.') || seg.ends_with(' ') {
            return bad("路徑段以句點或空白結尾");
        }
    }
    Ok(())
}

/// Symbolic link, or (Windows) any reparse point: junction, directory symlink, mount point.
pub fn is_link(meta: &std::fs::Metadata) -> bool {
    if meta.file_type().is_symlink() {
        return true;
    }
    #[cfg(windows)]
    {
        use std::os::windows::fs::MetadataExt;
        const FILE_ATTRIBUTE_REPARSE_POINT: u32 = 0x400;
        if meta.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT != 0 {
            return true;
        }
    }
    false
}

/// `root` + `rel`, refused when it could leave `root` (see the module comment). Nothing is created.
pub fn safe_path(root: &Path, rel: &str) -> Result<PathBuf, String> {
    check_rel(rel)?;
    let mut p = root.to_path_buf();
    let segs: Vec<&str> = rel.split('/').collect();
    for (i, seg) in segs.iter().enumerate() {
        p.push(seg);
        match std::fs::symlink_metadata(&p) {
            Ok(m) => {
                if is_link(&m) {
                    return Err(format!(
                        "拒絕寫入「{rel}」：專案裡的「{}」是連結（symlink／junction），它可能指向專案以外的位置。請把它換成一般的資料夾或檔案。",
                        segs[..=i].join("/")
                    ));
                }
                if i + 1 < segs.len() && !m.is_dir() {
                    return Err(format!("拒絕寫入「{rel}」：「{}」不是資料夾", segs[..=i].join("/")));
                }
                if i + 1 == segs.len() && m.is_dir() {
                    return Err(format!("拒絕寫入「{rel}」：這個位置是一個資料夾"));
                }
            }
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => {
                // nothing below a missing component can exist
                for rest in &segs[i + 1..] {
                    p.push(rest);
                }
                break;
            }
            Err(e) => return Err(format!("無法檢查「{}」：{e}", clean_path(&p))),
        }
    }
    Ok(p)
}

/// Create the parent folders of `rel` one level at a time, then confirm the real location of the parent is still
/// inside the real location of `root` (defence in depth against a link created between the check and the write).
pub fn prepare_parent(root: &Path, rel: &str) -> Result<PathBuf, String> {
    let dest = safe_path(root, rel)?;
    let parent = dest.parent().ok_or_else(|| format!("「{rel}」沒有上層資料夾"))?.to_path_buf();
    let mut p = root.to_path_buf();
    let segs: Vec<&str> = rel.split('/').collect();
    for seg in &segs[..segs.len() - 1] {
        p.push(seg);
        match std::fs::create_dir(&p) {
            Ok(()) => {}
            Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => {}
            Err(e) => return Err(format!("無法建立 {}：{e}", clean_path(&p))),
        }
        let m = std::fs::symlink_metadata(&p).map_err(|e| format!("無法檢查 {}：{e}", clean_path(&p)))?;
        if is_link(&m) || !m.is_dir() {
            return Err(format!("拒絕寫入「{rel}」：「{}」不是一般的資料夾", clean_path(&p)));
        }
    }
    let real_root = std::fs::canonicalize(root).map_err(|e| format!("無法解析專案資料夾 {}：{e}", clean_path(root)))?;
    let real_parent = std::fs::canonicalize(&parent).map_err(|e| format!("無法解析 {}：{e}", clean_path(&parent)))?;
    if !real_parent.starts_with(&real_root) {
        return Err(format!("拒絕寫入「{rel}」：實際位置 {} 不在專案資料夾 {} 裡", clean_path(&real_parent), clean_path(&real_root)));
    }
    Ok(dest)
}

/// The temporary file used while `dest` is being written (same folder, so the final rename stays on one volume).
pub fn tmp_path(dest: &Path) -> PathBuf {
    dest.with_file_name(format!("{}{TMP_SUFFIX}", dest.file_name().map(|n| n.to_string_lossy().to_string()).unwrap_or_default()))
}

/// Replace `dest` with the finished temporary file in one step. `dest` is never removed first.
pub fn replace(tmp: &Path, dest: &Path) -> Result<(), String> {
    if let Ok(m) = std::fs::symlink_metadata(dest) {
        if is_link(&m) {
            return Err(format!("拒絕取代 {}：它是連結", clean_path(dest)));
        }
        if m.is_dir() {
            return Err(format!("拒絕取代 {}：它是資料夾", clean_path(dest)));
        }
    }
    std::fs::rename(tmp, dest).map_err(|e| format!("無法更新 {}（原本的檔案沒有變動）：{e}", clean_path(dest)))?;
    sync_parent(dest);
    Ok(())
}

/// Make the rename itself durable (the directory entry). Best effort; Windows flushes metadata with the rename.
fn sync_parent(dest: &Path) {
    #[cfg(unix)]
    if let Some(d) = dest.parent() {
        if let Ok(f) = std::fs::File::open(d) {
            let _ = f.sync_all();
        }
    }
    #[cfg(not(unix))]
    let _ = dest;
}

/// Write `bytes` to `root`/`rel` atomically. Returns the destination path.
pub fn write_atomic(root: &Path, rel: &str, bytes: &[u8]) -> Result<PathBuf, String> {
    let dest = prepare_parent(root, rel)?;
    write_atomic_at(&dest, bytes).map_err(|e| format!("無法寫入 {rel}：{e}"))?;
    Ok(dest)
}

/// Atomic write to an already validated absolute path (git's own `info/exclude`, which lives in the git folder).
pub fn write_atomic_at(dest: &Path, bytes: &[u8]) -> Result<(), String> {
    let tmp = tmp_path(dest);
    let res = (|| -> Result<(), String> {
        let mut f = std::fs::File::create(&tmp).map_err(|e| e.to_string())?;
        f.write_all(bytes).map_err(|e| e.to_string())?;
        f.sync_all().map_err(|e| e.to_string())?;
        drop(f);
        replace(&tmp, dest)
    })();
    if res.is_err() {
        let _ = std::fs::remove_file(&tmp);
    }
    res
}

/// Remove the leftover temporary file of `rel`, if there is one (interrupted sync). Returns whether one was removed.
pub fn remove_tmp(root: &Path, rel: &str) -> Result<bool, String> {
    let dest = safe_path(root, rel)?;
    let tmp = tmp_path(&dest);
    match std::fs::symlink_metadata(&tmp) {
        Ok(m) if m.is_file() && !is_link(&m) => std::fs::remove_file(&tmp).map(|_| true).map_err(|e| format!("無法移除 {}：{e}", clean_path(&tmp))),
        _ => Ok(false),
    }
}

/// Keep the current content of `root`/`rel` at `root`/`backup_rel` before it is replaced. A hard link when the file
/// system supports it (no extra I/O: the atomic replacement gives the destination a new file, the link keeps the old
/// one), otherwise a copy. The original stays in place either way.
pub fn backup(root: &Path, rel: &str, backup_rel: &str) -> Result<(), String> {
    let from = safe_path(root, rel)?;
    let to = prepare_parent(root, backup_rel)?;
    if std::fs::symlink_metadata(&to).is_ok() {
        return Ok(()); // already backed up in this run
    }
    if std::fs::hard_link(&from, &to).is_ok() {
        return Ok(());
    }
    std::fs::copy(&from, &to).map(|_| ()).map_err(|e| format!("無法備份 {rel}：{e}"))
}

#[cfg(test)]
pub(crate) mod testutil {
    use std::path::Path;

    /// Make `link` point at the directory `target` (junction on Windows — no privilege needed; symlink elsewhere).
    /// Returns false when the platform refuses (the caller then skips the link part of its test).
    pub fn link_dir(target: &Path, link: &Path) -> bool {
        #[cfg(windows)]
        {
            std::process::Command::new("cmd").args(["/C", "mklink", "/J"]).arg(link).arg(target).output().map(|o| o.status.success()).unwrap_or(false)
        }
        #[cfg(unix)]
        {
            std::os::unix::fs::symlink(target, link).is_ok()
        }
    }

    /// Remove a directory link without touching its target.
    pub fn unlink_dir(link: &Path) {
        #[cfg(windows)]
        let _ = std::fs::remove_dir(link);
        #[cfg(unix)]
        let _ = std::fs::remove_file(link);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tmp(name: &str) -> PathBuf {
        let d = crate::util::test_tmp().join(format!("pikara-safefs-{name}-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir_all(&d).unwrap();
        d
    }

    #[test]
    fn relative_paths_cannot_name_anything_outside_the_root() {
        for ok in ["a", "scripts/render.mjs", "public/assets/models/cpu.glb", ".studio/pipeline.json", "a/b.c/d-e_f"] {
            assert!(check_rel(ok).is_ok(), "{ok}");
        }
        for bad in ["", "/etc/passwd", "../x", "a/../../x", "a/./b", "a//b", "a/", "C:/Windows/x", "a\\..\\b", "a/b:stream", "x.", "dir /f", "a\0b"] {
            assert!(check_rel(bad).is_err(), "{bad:?} must be refused");
        }
    }

    #[test]
    fn atomic_write_replaces_without_a_missing_window_and_leaves_no_tmp() {
        let d = tmp("atomic");
        let p = write_atomic(&d, "scripts/a.txt", b"one").unwrap();
        assert_eq!(std::fs::read(&p).unwrap(), b"one");
        write_atomic(&d, "scripts/a.txt", b"two").unwrap();
        assert_eq!(std::fs::read(&p).unwrap(), b"two");
        assert!(!tmp_path(&p).exists());
        // a destination that cannot be replaced (it is a folder): the error leaves everything as it was
        std::fs::create_dir_all(d.join("scripts/dir")).unwrap();
        assert!(write_atomic(&d, "scripts/dir", b"x").is_err());
        assert!(d.join("scripts/dir").is_dir());
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn backup_keeps_the_old_content_when_the_file_is_replaced() {
        let d = tmp("backup");
        write_atomic(&d, "a.bin", b"old").unwrap();
        backup(&d, "a.bin", ".studio/pipeline-backup/t1/a.bin").unwrap();
        write_atomic(&d, "a.bin", b"new").unwrap();
        assert_eq!(std::fs::read(d.join(".studio/pipeline-backup/t1/a.bin")).unwrap(), b"old");
        assert_eq!(std::fs::read(d.join("a.bin")).unwrap(), b"new");
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn nothing_is_written_through_a_link() {
        let d = tmp("link");
        let outside = tmp("link-outside");
        std::fs::write(outside.join("victim.txt"), b"do not touch").unwrap();
        std::fs::create_dir_all(d.join("public")).unwrap();
        if !testutil::link_dir(&outside, &d.join("public").join("assets")) {
            eprintln!("skipped: this platform did not allow creating a directory link");
            let _ = std::fs::remove_dir_all(&d);
            let _ = std::fs::remove_dir_all(&outside);
            return;
        }
        // through the link: refused, both for a new file and for an existing one
        for rel in ["public/assets/new.txt", "public/assets/victim.txt", "public/assets/sub/x.txt"] {
            let e = write_atomic(&d, rel, b"overwritten").unwrap_err();
            assert!(e.contains("連結"), "{rel}: {e}");
            assert!(safe_path(&d, rel).is_err());
            assert!(remove_tmp(&d, rel).is_err());
        }
        assert!(backup(&d, "public/assets/victim.txt", ".studio/b/victim.txt").is_err());
        assert_eq!(std::fs::read(outside.join("victim.txt")).unwrap(), b"do not touch");
        assert_eq!(std::fs::read_dir(&outside).unwrap().count(), 1, "nothing was created outside the project");
        testutil::unlink_dir(&d.join("public").join("assets"));
        let _ = std::fs::remove_dir_all(&d);
        let _ = std::fs::remove_dir_all(&outside);
    }
}
