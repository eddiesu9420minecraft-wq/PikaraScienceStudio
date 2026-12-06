//! Runtime messages in the UI language (CLI output, worker lines, errors).
//!
//! Messages are written in zh-TW in the code (the source language). Catalogs in `crates/studio-core/i18n/<code>.json`
//! map each zh-TW message to its translation; messages built with `format!` are keys with `{0}`, `{1}` …
//! (`i18n/extract.py` writes `keys.json` from the sources and regenerates `zh-CN.json` with OpenCC). `tr` matches the
//! finished message: exact keys first, then templates (most specific first); captured values that are themselves
//! zh-TW messages are translated too. Missing translations fall back to en-US (except zh-CN), then to zh-TW — and
//! `extract.py` reports coverage. JSON output keeps the zh-TW text in its fields (stable for scripts) and adds a
//! localized copy where the CLI prints one.
use regex::Regex;
use serde_json::Value;
use std::collections::HashMap;
use std::sync::OnceLock;

const CATALOGS: [(&str, &str); 7] = [
    ("zh-CN", include_str!("../i18n/zh-CN.json")),
    ("en-US", include_str!("../i18n/en-US.json")),
    ("ja-JP", include_str!("../i18n/ja-JP.json")),
    ("ko-KR", include_str!("../i18n/ko-KR.json")),
    ("de-DE", include_str!("../i18n/de-DE.json")),
    ("fr-FR", include_str!("../i18n/fr-FR.json")),
    ("es-ES", include_str!("../i18n/es-ES.json")),
];

struct Template {
    re: Regex,
    /// capture group i → placeholder number in the key
    slots: Vec<usize>,
    out: String,
    weight: usize,
}

pub struct Catalog {
    exact: HashMap<String, String>,
    templates: Vec<Template>,
    pub status: String,
}

fn cjk_count(s: &str) -> usize {
    s.chars().filter(|c| ('\u{3400}'..='\u{9fff}').contains(c)).count()
}

fn parse(src: &str) -> Catalog {
    let v: Value = serde_json::from_str(src).unwrap_or(Value::Null);
    let status = v["meta"]["status"].as_str().unwrap_or("").to_string();
    let ph = Regex::new(r"\{(\d+)\}").unwrap();
    let mut exact = HashMap::new();
    let mut templates = vec![];
    if let Some(m) = v["strings"].as_object() {
        for (k, t) in m {
            let Some(t) = t.as_str() else { continue };
            if !ph.is_match(k) {
                exact.insert(k.clone(), t.to_string());
                continue;
            }
            // a template must carry real words (≥ 2 CJK ideographs outside the placeholders): "{0}：{1}" would match
            // almost any line
            let literal = ph.replace_all(k, "");
            if cjk_count(&literal) < 2 {
                continue;
            }
            let mut pat = String::from("(?s)^");
            let mut slots = vec![];
            let mut last = 0;
            for c in ph.captures_iter(k) {
                let m0 = c.get(0).unwrap();
                pat.push_str(&regex::escape(&k[last..m0.start()]));
                pat.push_str("(.*?)");
                slots.push(c[1].parse::<usize>().unwrap_or(0));
                last = m0.end();
            }
            pat.push_str(&regex::escape(&k[last..]));
            pat.push('$');
            if let Ok(re) = Regex::new(&pat) {
                templates.push(Template { re, slots, out: t.to_string(), weight: literal.chars().count() });
            }
        }
    }
    templates.sort_by(|a, b| b.weight.cmp(&a.weight));
    Catalog { exact, templates, status }
}

fn catalogs() -> &'static HashMap<&'static str, Catalog> {
    static C: OnceLock<HashMap<&'static str, Catalog>> = OnceLock::new();
    C.get_or_init(|| CATALOGS.iter().map(|(code, src)| (*code, parse(src))).collect())
}

pub fn catalog(lang: &str) -> Option<&'static Catalog> {
    catalogs().get(lang)
}

fn lookup(lang: &str, s: &str, depth: u8) -> Option<String> {
    let c = catalog(lang)?;
    if let Some(t) = c.exact.get(s) {
        return Some(t.clone());
    }
    for t in &c.templates {
        if let Some(caps) = t.re.captures(s) {
            let mut out = t.out.clone();
            for (i, slot) in t.slots.iter().enumerate() {
                let val = caps.get(i + 1).map(|m| m.as_str()).unwrap_or("");
                let val = if depth < 3 && cjk_count(val) > 0 { tr_depth(lang, val, depth + 1) } else { val.to_string() };
                out = out.replace(&format!("{{{slot}}}"), &val);
            }
            return Some(out);
        }
    }
    None
}

fn tr_depth(lang: &str, s: &str, depth: u8) -> String {
    if lang == "zh-TW" || s.is_empty() || cjk_count(s) == 0 {
        return s.to_string();
    }
    // the message as written first (some keys keep their indentation), then without the printer's padding
    if let Some(t) = lookup(lang, s, depth) {
        return t;
    }
    // padding added by the printer ("  通過 2・警告 0") is not part of the message
    let core = s.trim_matches(|c: char| c == ' ' || c == '\t');
    if core.len() != s.len() {
        let start = s.find(core).unwrap_or(0);
        return format!("{}{}{}", &s[..start], tr_depth(lang, core, depth), &s[start + core.len()..]);
    }
    if let Some(t) = lookup(lang, s, depth) {
        return t;
    }
    if lang != "zh-CN" && lang != "en-US" {
        if let Some(t) = lookup("en-US", s, depth) {
            return t;
        }
    }
    if s.contains('\n') {
        let lines: Vec<&str> = s.split('\n').collect();
        if lines.len() > 1 {
            return lines.iter().map(|l| tr_depth(lang, l, depth)).collect::<Vec<_>>().join("\n");
        }
    }
    s.to_string()
}

/// `s` (a zh-TW message, possibly formatted) in `lang`; unknown messages come back unchanged.
pub fn tr(lang: &str, s: &str) -> String {
    tr_depth(lang, s, 0)
}

/// Is there a real translation (not a fallback) of `s` in `lang`?
pub fn has(lang: &str, s: &str) -> bool {
    lang == "zh-TW" || lookup(lang, s, 0).is_some()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn catalogs_parse_and_keep_placeholders() {
        let ph = Regex::new(r"\{\d+\}").unwrap();
        for (code, src) in CATALOGS {
            let v: Value = serde_json::from_str(src).unwrap_or_else(|e| panic!("{code}.json: {e}"));
            for (k, t) in v["strings"].as_object().unwrap() {
                let mut a: Vec<_> = ph.find_iter(k).map(|m| m.as_str()).collect();
                let tt = t.as_str().unwrap();
                let mut b: Vec<_> = ph.find_iter(tt).map(|m| m.as_str()).collect();
                a.sort();
                b.sort();
                assert_eq!(a, b, "{code}: placeholders of {k:?} → {tt:?}");
            }
        }
    }

    #[test]
    fn exact_template_nested_and_fallback() {
        // zh-TW is the source
        assert_eq!(tr("zh-TW", "請先停止這次製作"), "請先停止這次製作");
        // zh-CN is generated for every key
        assert_eq!(tr("zh-CN", "請先停止這次製作"), "请先停止这次制作");
        // template with a value
        let cn = tr("zh-CN", "建立工作樹失敗：disk full");
        assert_eq!(cn, "创建工作树失败：disk full");
        // an empty value and printer padding still match
        assert_eq!(tr("zh-CN", "  請先停止這次製作"), "  请先停止这次制作");
        assert!(!tr("en-US", "  成品：projects/EP01/output/a.mp4").contains("成品"));
        // unknown text and non-Chinese text pass through
        assert_eq!(tr("en-US", "plain ascii"), "plain ascii");
        assert_eq!(tr("en-US", "完全沒有這句話的翻譯〇〇"), "完全沒有這句話的翻譯〇〇");
        // every non-Chinese catalog translates a CLI message
        for code in ["en-US", "ja-JP", "ko-KR", "de-DE", "fr-FR", "es-ES"] {
            let t = tr(code, "請先停止這次製作");
            assert!(cjk_count(&t) == 0 || code == "ja-JP", "{code}: {t}");
            assert_ne!(t, "請先停止這次製作", "{code}");
            let t = tr(code, "建立工作樹失敗：disk full");
            assert!(t.contains("disk full") && !t.contains("建立工作樹失敗"), "{code}: {t}");
        }
    }
}
