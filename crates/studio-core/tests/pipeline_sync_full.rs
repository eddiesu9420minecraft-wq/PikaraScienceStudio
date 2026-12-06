//! Integration test: a full pipeline sync with this build's real bundle (every embedded text file and every asset of
//! `pipeline/public/assets` — a few hundred files, ~80 MB) into a fresh project folder.
//!
//! It is NOT part of the normal test run. The unit tests in `src/pipeline_sync.rs` cover the logic with a handful of
//! small generated files; this one exists to prove the real bundle installs completely, and it writes a lot, so it
//! runs only when asked for, in a folder chosen by whoever runs it:
//!
//! ```text
//! PIKARA_FULL_SYNC_TEST=1 PIKARA_TEST_TMP=<isolated folder> cargo test -p studio-core --test pipeline_sync_full -- --ignored
//! ```
use studio_core::assetpack;
use studio_core::pipeline_sync::{self, Bundle, Options};

#[test]
#[ignore = "copies the whole asset pack; run on purpose with PIKARA_FULL_SYNC_TEST=1 and --ignored"]
fn full_bundle_installs_completely_and_a_second_sync_writes_nothing() {
    if std::env::var("PIKARA_FULL_SYNC_TEST").as_deref() != Ok("1") {
        eprintln!("skipped: set PIKARA_FULL_SYNC_TEST=1 to run the full asset sync");
        return;
    }
    let bundle = Bundle::embedded();
    assert!(!bundle.assets.is_empty(), "this build carries no assets");
    let root = studio_core::util::test_tmp().join(format!("pikara-fullsync-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&root);
    std::fs::create_dir_all(root.join("scripts")).unwrap();
    std::fs::write(root.join("package.json"), "{}").unwrap();
    std::fs::write(root.join("scripts/render.mjs"), "old render").unwrap();
    // the user's own library must survive
    std::fs::create_dir_all(root.join("public/assets/library/user")).unwrap();
    std::fs::write(root.join("public/assets/library/user/mine.m4a"), b"my music").unwrap();

    let pipeline = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../pipeline");
    let src = || Some(vec![assetpack::Source::Dir(pipeline.clone())]);
    let r = pipeline_sync::sync_with(&root, Options { commit: false, sources: src(), ..Default::default() }).unwrap();
    assert!(r["unavailable"].as_array().unwrap().is_empty(), "{}", r["unavailable"]);
    assert!(r["blocked"].as_array().unwrap().is_empty(), "{}", r["blocked"]);
    for (rel, size, want) in bundle.assets {
        let (s, h) = assetpack::file_sha(&root.join(rel)).unwrap();
        assert_eq!((s, h.as_str()), (*size, *want), "{rel}");
    }
    for (rel, _) in bundle.files {
        assert!(root.join(rel).is_file(), "{rel} was not synced");
    }
    assert_eq!(std::fs::read(root.join("public/assets/library/user/mine.m4a")).unwrap(), b"my music");

    // second sync: everything is skipped by SHA-256
    let again = pipeline_sync::sync_with(&root, Options { commit: false, sources: src(), rehash: true, ..Default::default() }).unwrap();
    assert!(again["changed"].as_array().unwrap().is_empty(), "{}", again["changed"]);
    assert_eq!(again["bytesCopied"], 0);
    assert_eq!(again["unchanged"].as_u64().unwrap() as usize, bundle.files.len() + bundle.assets.len());
    let _ = std::fs::remove_dir_all(&root);
}
