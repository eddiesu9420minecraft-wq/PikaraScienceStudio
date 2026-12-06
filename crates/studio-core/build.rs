// Embeds the pipeline (text files) and the asset-pack index (path, size, SHA-256 of every large binary) of this
// source tree into studio-core. Rules: src/pipeline_rules.rs (shared with the runtime).
//
// Output: $OUT_DIR/pipeline_bundle.rs
//   pub const FILES:  &[(&str, &[u8])]       text files, `include_bytes!`
//   pub const ASSETS: &[(&str, u64, &str)]   asset pack index (the binaries themselves are NOT in the exe)
use sha2::{Digest, Sha256};
use std::fmt::Write as _;
use std::io::Read;
use std::path::Path;

include!("src/pipeline_rules.rs");

fn sha_file(p: &Path) -> (u64, String) {
    let mut f = std::fs::File::open(p).unwrap_or_else(|e| panic!("cannot read {}: {e}", p.display()));
    let mut h = Sha256::new();
    let mut buf = vec![0u8; 1 << 20];
    let mut n = 0u64;
    loop {
        let k = f.read(&mut buf).unwrap_or_else(|e| panic!("cannot read {}: {e}", p.display()));
        if k == 0 {
            break;
        }
        h.update(&buf[..k]);
        n += k as u64;
    }
    (n, h.finalize().iter().map(|b| format!("{b:02x}")).collect())
}

fn main() {
    let manifest = Path::new(env!("CARGO_MANIFEST_DIR"));
    let pipeline = manifest.join("..").join("..").join("pipeline");
    let pipeline = pipeline.canonicalize().unwrap_or(pipeline);
    let mut files = String::from("pub const FILES: &[(&str, &[u8])] = &[\n");
    let mut assets = String::from("pub const ASSETS: &[(&str, u64, &str)] = &[\n");
    for (rel, class) in walk_managed(&pipeline) {
        let abs = pipeline.join(rel.replace('/', std::path::MAIN_SEPARATOR_STR));
        match class {
            Class::Text => {
                // forward slashes: valid in include_bytes! on every OS, and no escaping problems
                let lit = abs.to_string_lossy().replace('\\', "/");
                let lit = lit.strip_prefix("//?/").unwrap_or(&lit).to_string();
                writeln!(files, "    ({rel:?}, include_bytes!({lit:?}) as &[u8]),").unwrap();
            }
            Class::Asset => {
                let (size, sha) = sha_file(&abs);
                writeln!(assets, "    ({rel:?}, {size}, {sha:?}),").unwrap();
            }
            Class::None => {}
        }
    }
    files.push_str("];\n");
    assets.push_str("];\n");
    let out = Path::new(&std::env::var("OUT_DIR").unwrap()).join("pipeline_bundle.rs");
    std::fs::write(&out, format!("{files}{assets}")).unwrap();
    for root in WALK_ROOTS {
        println!("cargo:rerun-if-changed={}", pipeline.join(root).display());
    }
    println!("cargo:rerun-if-changed=src/pipeline_rules.rs");
    println!("cargo:rerun-if-changed=build.rs");
}
