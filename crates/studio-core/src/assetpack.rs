//! Asset pack: the large binary assets of the v0.4 pipeline (GLB models and their thumbnails, HDRI maps, the shipped
//! music / sound-effect / ambience library).
//!
//! They are not embedded in the exe (100–200 MB would be paid by every download, every update and every link). The exe
//! embeds only the **index** — path, size and SHA-256 of every asset of the source tree it was built from
//! (`pipeline_sync::ASSETS`, written by build.rs) — and the binaries travel in one file, `pikara-assets.pak`:
//!
//! ```text
//! "PKPAK1\n"  u64-LE index length  index JSON  file bytes…
//! index = {"version": 1, "id": "<pack id>", "files": [{"path", "size", "sha256", "offset"}]}
//! ```
//! Stored, not compressed (GLB, HDR, FLAC and AAC do not shrink much; the installer compresses the whole file anyway),
//! so a file is copied straight out of the pack and hashed while it is copied.
//!
//! Integrity: content-addressed. A file is taken from a source only when the source's entry has the size and SHA-256
//! the exe expects, and the bytes are hashed again while they are written; a pack built from another source tree
//! (older Studio, damaged download) can therefore never put a wrong asset into a project — the file is reported as
//! "not available" instead. `verify` re-hashes a whole pack.
//!
//! Where the pack is looked for (first match per file wins):
//!   1. `PIKARA_ASSET_PACK` (a `.pak` file, or a pipeline folder with loose files);
//!   2. next to the executable: `pikara-assets.pak`, `resources/pikara-assets.pak`, macOS `../Resources/…`,
//!      Linux `../share/pikara-science-studio/…`;
//!   3. the data folder: `<data>/assets/pikara-assets.pak` (for a single-exe install: put the release asset there);
//!   4. `PIKARA_PIPELINE_DIR`, and in debug / test builds the source tree this exe was built from.
use crate::util::clean_path;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::collections::HashMap;
use std::io::{Read, Seek, SeekFrom, Write};
use std::path::{Path, PathBuf};

pub const PACK_NAME: &str = "pikara-assets.pak";
const MAGIC: &[u8; 7] = b"PKPAK1\n";

fn hex(h: Sha256) -> String {
    h.finalize().iter().map(|b| format!("{b:02x}")).collect()
}

/// Id of a set of assets: hash of every (path, size, sha256), in path order.
pub fn id_of<'a>(entries: impl Iterator<Item = (&'a str, u64, &'a str)>) -> String {
    let mut v: Vec<(&str, u64, &str)> = entries.collect();
    v.sort();
    let mut h = Sha256::new();
    for (p, s, d) in v {
        h.update(format!("{p}\0{s}\0{d}\n").as_bytes());
    }
    hex(h)[..16].to_string()
}

/// The assets this build expects (from the source tree it was built from).
pub fn expected() -> &'static [(&'static str, u64, &'static str)] {
    crate::pipeline_sync::ASSETS
}

pub fn expected_id() -> String {
    id_of(expected().iter().copied())
}

pub fn expected_bytes() -> u64 {
    expected().iter().map(|e| e.1).sum()
}

/// SHA-256 and size of a file (streamed).
pub fn file_sha(p: &Path) -> Result<(u64, String), String> {
    let mut f = std::fs::File::open(p).map_err(|e| format!("無法讀取 {}：{e}", clean_path(p)))?;
    let mut h = Sha256::new();
    let mut buf = vec![0u8; 1 << 20];
    let mut n = 0u64;
    loop {
        let k = f.read(&mut buf).map_err(|e| format!("無法讀取 {}：{e}", clean_path(p)))?;
        if k == 0 {
            break;
        }
        h.update(&buf[..k]);
        n += k as u64;
    }
    Ok((n, hex(h)))
}

// ------------------------------------------------------------------ building a pack

/// Write a pack from a pipeline folder (packaging step: `--cli asset-pack build --pipeline <dir> --out <file>`).
pub fn build(pipeline: &Path, out: &Path) -> Result<Value, String> {
    let rels: Vec<String> = crate::pipeline_sync::walk_managed(pipeline).into_iter().filter(|(_, c)| *c == crate::pipeline_sync::Class::Asset).map(|(r, _)| r).collect();
    let mut files = vec![];
    let mut offset = 0u64;
    for rel in &rels {
        let (size, sha) = file_sha(&pipeline.join(crate::platform::native(rel)))?;
        files.push(json!({"path": rel, "size": size, "sha256": sha, "offset": offset}));
        offset += size;
    }
    let id = id_of(files.iter().map(|f| (f["path"].as_str().unwrap_or(""), f["size"].as_u64().unwrap_or(0), f["sha256"].as_str().unwrap_or(""))));
    // deterministic: same assets -> byte-identical pack (same SHA-256), so an installer such as CYW does not download it again
    let index = json!({"version": 1, "id": id, "files": files});
    let index_bytes = serde_json::to_vec(&index).map_err(|e| e.to_string())?;
    if let Some(d) = out.parent() {
        std::fs::create_dir_all(d).map_err(|e| e.to_string())?;
    }
    let tmp = out.with_extension("pak-tmp");
    {
        let file = std::fs::File::create(&tmp).map_err(|e| format!("無法建立 {}：{e}", clean_path(&tmp)))?;
        let mut w = std::io::BufWriter::new(&file);
        w.write_all(MAGIC).and_then(|_| w.write_all(&(index_bytes.len() as u64).to_le_bytes())).and_then(|_| w.write_all(&index_bytes)).map_err(|e| e.to_string())?;
        for rel in &rels {
            let mut f = std::fs::File::open(pipeline.join(crate::platform::native(rel))).map_err(|e| format!("無法讀取 {rel}：{e}"))?;
            std::io::copy(&mut f, &mut w).map_err(|e| format!("無法寫入 {rel}：{e}"))?;
        }
        w.flush().map_err(|e| e.to_string())?;
        drop(w);
        file.sync_all().map_err(|e| e.to_string())?;
    }
    crate::safefs::replace(&tmp, out)?;
    let (bytes, sha) = file_sha(out)?;
    Ok(json!({"ok": true, "path": clean_path(out), "id": id, "files": rels.len(), "bytes": bytes, "sha256": sha,
              "matchesThisBuild": id == expected_id(), "expectedId": expected_id()}))
}

// ------------------------------------------------------------------ sources

#[derive(Debug, Clone)]
pub struct PackEntry {
    size: u64,
    sha256: String,
    offset: u64,
}

#[derive(Debug)]
pub enum Source {
    Pack { path: PathBuf, id: String, data_start: u64, entries: HashMap<String, PackEntry> },
    /// A pipeline folder with loose files (development, tests).
    Dir(PathBuf),
}

/// Read a pack's header and index (no file data is read).
pub fn open(path: &Path) -> Result<Source, String> {
    let mut f = std::fs::File::open(path).map_err(|e| format!("無法開啟資產包 {}：{e}", clean_path(path)))?;
    let total = f.metadata().map(|m| m.len()).unwrap_or(0);
    let mut head = [0u8; 15];
    f.read_exact(&mut head).map_err(|_| format!("{} 不是 Pikara 資產包（檔案太短）", clean_path(path)))?;
    if &head[..7] != MAGIC {
        return Err(format!("{} 不是 Pikara 資產包（檔頭不符）", clean_path(path)));
    }
    let n = u64::from_le_bytes(head[7..15].try_into().unwrap());
    if n == 0 || n > 64 << 20 || 15 + n > total {
        return Err(format!("{} 的索引長度不正確（檔案可能不完整）", clean_path(path)));
    }
    let mut ib = vec![0u8; n as usize];
    f.read_exact(&mut ib).map_err(|e| format!("讀取資產包索引失敗：{e}"))?;
    let index: Value = serde_json::from_slice(&ib).map_err(|e| format!("資產包索引不是有效的 JSON：{e}"))?;
    let data_start = 15 + n;
    let mut entries = HashMap::new();
    for e in index["files"].as_array().cloned().unwrap_or_default() {
        let (Some(p), Some(size), Some(sha), Some(off)) = (e["path"].as_str(), e["size"].as_u64(), e["sha256"].as_str(), e["offset"].as_u64()) else {
            return Err("資產包索引缺少欄位".into());
        };
        if data_start + off + size > total {
            return Err(format!("資產包不完整：{p} 超出檔案結尾（下載可能中斷）"));
        }
        entries.insert(p.to_string(), PackEntry { size, sha256: sha.to_string(), offset: off });
    }
    Ok(Source::Pack { path: path.to_path_buf(), id: index["id"].as_str().unwrap_or("").to_string(), data_start, entries })
}

impl Source {
    pub fn describe(&self) -> String {
        match self {
            Source::Pack { path, .. } => clean_path(path),
            Source::Dir(d) => format!("{}（資料夾）", clean_path(d)),
        }
    }

    /// Can this source supply `rel` with exactly this size and hash? (A folder is only checked when copying.)
    pub fn has(&self, rel: &str, size: u64, sha: &str) -> bool {
        match self {
            Source::Pack { entries, .. } => entries.get(rel).is_some_and(|e| e.size == size && e.sha256 == sha),
            Source::Dir(d) => std::fs::metadata(d.join(crate::platform::native(rel))).map(|m| m.is_file() && m.len() == size).unwrap_or(false),
        }
    }

    /// Copy one asset to `root`/`rel`: written to `<name>.studio-tmp`, hashed while it is copied, flushed, and only
    /// then renamed over the destination in one step (`safefs::replace` — the destination is never deleted first).
    /// A hash mismatch, a full disk or a crash leaves the destination exactly as it was. `before_replace` runs after
    /// the new content is verified and right before the replacement (the caller backs up the old file there).
    pub fn copy_to(&self, rel: &str, sha: &str, root: &Path, before_replace: &dyn Fn() -> Result<(), String>) -> Result<u64, String> {
        let dest = crate::safefs::prepare_parent(root, rel)?;
        let dest = dest.as_path();
        let tmp = crate::safefs::tmp_path(dest);
        let res = (|| -> Result<u64, String> {
            let mut out = std::fs::File::create(&tmp).map_err(|e| format!("無法寫入 {}：{e}", clean_path(&tmp)))?;
            let mut h = Sha256::new();
            let mut buf = vec![0u8; 1 << 20];
            let mut copied = 0u64;
            let mut pump = |r: &mut dyn Read, limit: u64| -> Result<(), String> {
                let mut left = limit;
                while left > 0 {
                    let want = left.min(buf.len() as u64) as usize;
                    let k = r.read(&mut buf[..want]).map_err(|e| format!("讀取 {rel} 失敗：{e}"))?;
                    if k == 0 {
                        break;
                    }
                    h.update(&buf[..k]);
                    out.write_all(&buf[..k]).map_err(|e| format!("寫入 {rel} 失敗（磁碟空間不足？）：{e}"))?;
                    left -= k as u64;
                    copied += k as u64;
                }
                Ok(())
            };
            match self {
                Source::Pack { path, data_start, entries, .. } => {
                    let e = entries.get(rel).ok_or_else(|| format!("資產包裡沒有 {rel}"))?;
                    let mut f = std::fs::File::open(path).map_err(|e| format!("無法開啟資產包：{e}"))?;
                    f.seek(SeekFrom::Start(data_start + e.offset)).map_err(|e| e.to_string())?;
                    pump(&mut f, e.size)?;
                }
                Source::Dir(d) => {
                    let mut f = std::fs::File::open(d.join(crate::platform::native(rel))).map_err(|e| format!("無法讀取 {rel}：{e}"))?;
                    pump(&mut f, u64::MAX)?;
                }
            }
            out.flush().map_err(|e| e.to_string())?;
            out.sync_all().map_err(|e| format!("寫入 {rel} 失敗：{e}"))?;
            drop(out);
            let got = hex(h);
            if got != sha {
                return Err(format!("{rel} 的內容與這個版本預期的不符（預期 {}…，實際 {}…）；資產包可能損毀或來自其他版本", &sha[..12.min(sha.len())], &got[..12]));
            }
            before_replace()?;
            crate::safefs::replace(&tmp, dest)?;
            Ok(copied)
        })();
        if res.is_err() {
            let _ = std::fs::remove_file(&tmp);
        }
        res
    }
}

fn candidates() -> Vec<PathBuf> {
    let mut v = vec![];
    if let Ok(p) = std::env::var("PIKARA_ASSET_PACK") {
        if !p.is_empty() {
            v.push(PathBuf::from(p));
        }
    }
    if let Some(dir) = std::env::current_exe().ok().and_then(|e| e.parent().map(Path::to_path_buf)) {
        v.push(dir.join(PACK_NAME));
        v.push(dir.join("resources").join(PACK_NAME));
        v.push(dir.join("..").join("Resources").join(PACK_NAME));
        v.push(dir.join("..").join("share").join("pikara-science-studio").join(PACK_NAME));
    }
    v.push(crate::util::data_dir().join("assets").join(PACK_NAME));
    if let Ok(p) = std::env::var("PIKARA_PIPELINE_DIR") {
        if !p.is_empty() {
            v.push(PathBuf::from(p));
        }
    }
    #[cfg(any(test, debug_assertions))]
    v.push(Path::new(env!("CARGO_MANIFEST_DIR")).join("..").join("..").join("pipeline"));
    v
}

/// Every usable source, in priority order, with the problems of the unusable ones.
pub fn sources() -> (Vec<Source>, Vec<String>) {
    let mut out = vec![];
    let mut problems = vec![];
    for c in candidates() {
        if c.is_dir() {
            if c.join("public").join("assets").is_dir() {
                out.push(Source::Dir(c));
            }
        } else if c.is_file() {
            match open(&c) {
                Ok(s) => out.push(s),
                Err(e) => problems.push(e),
            }
        }
    }
    (out, problems)
}

/// What `build-info`, the diagnostics page and `pipeline-sync --check` report about the pack.
pub fn status() -> Value {
    let (srcs, problems) = sources();
    let exp = expected();
    let available = exp.iter().filter(|(p, s, d)| srcs.iter().any(|x| x.has(p, *s, d))).count();
    let pack_ids: Vec<String> = srcs.iter().filter_map(|s| if let Source::Pack { id, .. } = s { Some(id.clone()) } else { None }).collect();
    json!({
        "id": expected_id(), "files": exp.len(), "bytes": expected_bytes(),
        "available": available == exp.len(), "availableFiles": available,
        "source": srcs.first().map(|s| s.describe()),
        "sources": srcs.iter().map(|s| s.describe()).collect::<Vec<_>>(),
        "packIds": pack_ids,
        "problems": problems,
        "expectedAt": crate::util::data_dir().join("assets").join(PACK_NAME),
    })
}

/// Re-hash every file of a pack (`--cli asset-pack verify`): proves the download / installation is intact.
pub fn verify(path: &Path) -> Result<Value, String> {
    let src = open(path)?;
    let Source::Pack { path: p, id, data_start, entries } = &src else { unreachable!() };
    let mut f = std::fs::File::open(p).map_err(|e| e.to_string())?;
    let mut bad = vec![];
    let mut names: Vec<&String> = entries.keys().collect();
    names.sort();
    let mut buf = vec![0u8; 1 << 20];
    for name in &names {
        let e = &entries[*name];
        f.seek(SeekFrom::Start(data_start + e.offset)).map_err(|e| e.to_string())?;
        let mut h = Sha256::new();
        let mut left = e.size;
        while left > 0 {
            let want = left.min(buf.len() as u64) as usize;
            let k = f.read(&mut buf[..want]).map_err(|e| e.to_string())?;
            if k == 0 {
                break;
            }
            h.update(&buf[..k]);
            left -= k as u64;
        }
        if left > 0 || hex(h) != e.sha256 {
            bad.push((*name).clone());
        }
    }
    let computed = id_of(entries.iter().map(|(p, e)| (p.as_str(), e.size, e.sha256.as_str())));
    let exp = expected();
    let missing: Vec<&str> = exp.iter().filter(|(p, s, d)| !src.has(p, *s, d)).map(|e| e.0).collect();
    Ok(json!({
        "ok": bad.is_empty() && computed == *id, "path": clean_path(path), "id": id, "computedId": computed, "files": entries.len(),
        "corrupt": bad, "matchesThisBuild": *id == expected_id() && missing.is_empty(), "expectedId": expected_id(),
        "missingForThisBuild": missing.len(),
    }))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tmp(name: &str) -> PathBuf {
        let d = crate::util::test_tmp().join(format!("pikara-pack-{name}-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir_all(&d).unwrap();
        d
    }

    fn fake_pipeline(d: &Path) {
        std::fs::create_dir_all(d.join("public/assets/models/thumbs")).unwrap();
        std::fs::create_dir_all(d.join("public/assets/hdri")).unwrap();
        std::fs::create_dir_all(d.join("public/assets/library/user")).unwrap();
        std::fs::create_dir_all(d.join("public/assets/library/music")).unwrap();
        std::fs::write(d.join("public/assets/models/a.glb"), vec![7u8; 300_000]).unwrap();
        std::fs::write(d.join("public/assets/models/thumbs/a.png"), b"png").unwrap();
        std::fs::write(d.join("public/assets/models/manifest.json"), b"{}").unwrap();
        std::fs::write(d.join("public/assets/hdri/s.hdr"), b"hdr-data").unwrap();
        std::fs::write(d.join("public/assets/library/music/m.m4a"), b"aac").unwrap();
        std::fs::write(d.join("public/assets/library/library.json"), b"{}").unwrap();
        std::fs::write(d.join("public/assets/library/library.user.json"), b"{}").unwrap();
        std::fs::write(d.join("public/assets/library/user/mine.m4a"), b"user").unwrap();
    }

    #[test]
    fn build_open_copy_verify_and_detect_corruption() {
        let d = tmp("build");
        fake_pipeline(&d);
        let pak = d.join("out").join(PACK_NAME);
        let r = build(&d, &pak).unwrap();
        // manifest.json / library.json are text (embedded), the user's library is never packed
        assert_eq!(r["files"], 4, "{r}");
        // reproducible: the same assets give a byte-identical pack (an installer keeps it across app updates)
        let again = build(&d, &d.join("out2").join(PACK_NAME)).unwrap();
        assert_eq!(again["sha256"], r["sha256"]);
        let src = open(&pak).unwrap();
        let (size, sha) = file_sha(&d.join("public/assets/models/a.glb")).unwrap();
        assert!(src.has("public/assets/models/a.glb", size, &sha));
        assert!(!src.has("public/assets/library/user/mine.m4a", 4, "x"));
        assert!(!src.has("public/assets/models/a.glb", size, "0000"), "another version's file is not offered");
        let proj = d.join("proj");
        std::fs::create_dir_all(&proj).unwrap();
        let dest = proj.join("public/assets/models/a.glb");
        let ok = || Ok(());
        assert_eq!(src.copy_to("public/assets/models/a.glb", &sha, &proj, &ok).unwrap(), size);
        assert_eq!(file_sha(&dest).unwrap().1, sha);
        assert_eq!(verify(&pak).unwrap()["ok"], true);

        // flip one byte inside the data area: verify names the file, copy refuses and leaves the target alone
        let mut bytes = std::fs::read(&pak).unwrap();
        let n = bytes.len();
        bytes[n - 200_000] ^= 0xff;
        std::fs::write(&pak, &bytes).unwrap();
        let v = verify(&pak).unwrap();
        assert_eq!(v["ok"], false);
        assert_eq!(v["corrupt"], json!(["public/assets/models/a.glb"]));
        let src = open(&pak).unwrap();
        std::fs::write(&dest, b"previous").unwrap();
        let e = src.copy_to("public/assets/models/a.glb", &sha, &proj, &ok).unwrap_err();
        assert!(e.contains("不符"), "{e}");
        assert_eq!(std::fs::read(&dest).unwrap(), b"previous");
        assert!(!dest.with_file_name("a.glb.studio-tmp").exists());
        // the backup step fails (disk full, …): the verified copy is discarded, the destination still untouched
        let src_ok = Source::Dir(d.clone());
        let fail = || Err("no space for the backup".to_string());
        assert!(src_ok.copy_to("public/assets/models/a.glb", &sha, &proj, &fail).is_err());
        assert_eq!(std::fs::read(&dest).unwrap(), b"previous");
        assert!(!dest.with_file_name("a.glb.studio-tmp").exists());
        // and a path that tries to leave the project is refused before anything is written
        assert!(src_ok.copy_to("../escape.glb", &sha, &proj, &ok).is_err());
        assert!(!d.join("escape.glb").exists());

        // truncated download
        std::fs::write(&pak, &bytes[..n - 1000]).unwrap();
        assert!(open(&pak).unwrap_err().contains("不完整"));
        std::fs::write(&pak, b"not a pack at all").unwrap();
        assert!(open(&pak).is_err());
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn id_is_order_independent_and_content_sensitive() {
        let a = id_of([("b", 1, "x"), ("a", 2, "y")].into_iter());
        let b = id_of([("a", 2, "y"), ("b", 1, "x")].into_iter());
        assert_eq!(a, b);
        assert_ne!(a, id_of([("a", 2, "y"), ("b", 1, "z")].into_iter()));
    }
}
