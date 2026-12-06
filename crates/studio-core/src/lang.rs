//! Language registry shared by the GUI, the CLI, Python and Remotion: `pipeline/scripts/languages.json` (BCP-47),
//! embedded here and synced into every project with the other pipeline scripts. Status fields are measured facts.

use once_cell::sync::Lazy;
use serde::{Deserialize, Serialize};
use serde_json::Value;

pub const REGISTRY_JSON: &str = include_str!("../../../pipeline/scripts/languages.json");

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct Lang {
    pub code: String,
    pub english: String,
    pub native: String,
    pub script: String,
    #[serde(default)]
    pub aliases: Vec<String>,
    /// source | generated | draft | reviewed | none
    pub ui_strings: String,
    /// tested | partial | untested | unsupported
    pub video: String,
    pub whisper: String,
    pub tts: Value,
    pub rate: Value,
    pub font: String,
}

#[derive(Debug, Clone, Deserialize)]
struct Registry {
    default: String,
    languages: Vec<Lang>,
}

static REG: Lazy<Registry> = Lazy::new(|| serde_json::from_str(REGISTRY_JSON).expect("pipeline/scripts/languages.json"));

pub fn all() -> &'static [Lang] {
    &REG.languages
}

pub fn default_code() -> &'static str {
    &REG.default
}

/// Canonical BCP-47 code for a code or alias (case-insensitive, `_` = `-`): "zh-tw" → "zh-TW", "en" → "en-US".
pub fn normalize(code: &str) -> Option<&'static Lang> {
    let c = code.trim().replace('_', "-").to_ascii_lowercase();
    if c.is_empty() {
        return None;
    }
    all().iter().find(|l| l.code.to_ascii_lowercase() == c || l.aliases.iter().any(|a| a.replace('_', "-").to_ascii_lowercase() == c))
}

/// UI language for command-line output: `--lang` beats `PIKARA_LANG`, then `LANG` / `LC_ALL` (POSIX), then zh-TW.
pub fn cli_lang(arg: Option<&str>) -> &'static str {
    let from_env = |k: &str| std::env::var(k).ok().map(|v| v.split('.').next().unwrap_or("").to_string());
    for c in [arg.map(String::from), from_env("PIKARA_LANG"), from_env("LC_ALL"), from_env("LANG")].into_iter().flatten() {
        if let Some(l) = normalize(&c) {
            return &l.code;
        }
    }
    default_code()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn eight_languages_bcp47_with_honest_status() {
        let codes: Vec<&str> = all().iter().map(|l| l.code.as_str()).collect();
        assert_eq!(codes, ["zh-TW", "zh-CN", "en-US", "ja-JP", "ko-KR", "de-DE", "fr-FR", "es-ES"]);
        assert_eq!(default_code(), "zh-TW");
        for l in all() {
            assert!(["source", "generated", "draft", "reviewed", "none"].contains(&l.ui_strings.as_str()), "{}", l.code);
            assert!(["tested", "partial", "untested", "unsupported"].contains(&l.video.as_str()), "{}", l.code);
            // a language whose voice was not verified cannot be marked as fully tested
            if l.tts["status"] != "tested" {
                assert_ne!(l.video, "tested", "{}: video tested but voice not", l.code);
            }
        }
    }

    #[test]
    fn aliases_and_legacy_codes() {
        assert_eq!(normalize("zh_tw").unwrap().code, "zh-TW");
        assert_eq!(normalize("en").unwrap().code, "en-US");
        assert_eq!(normalize("ZH-HANS").unwrap().code, "zh-CN");
        assert!(normalize("xx-YY").is_none());
        assert_eq!(cli_lang(Some("ja")), "ja-JP");
    }
}
