//! Native Windows "Open file" dialog (GetOpenFileNameW) for importing material — no plugin, no extra permissions:
//! the web UI only receives the paths the user picked.

#[cfg(windows)]
pub fn pick_files(title: &str, multi: bool) -> Result<Vec<String>, String> {
    use windows_sys::Win32::UI::Controls::Dialogs::{GetOpenFileNameW, OFN_ALLOWMULTISELECT, OFN_EXPLORER, OFN_FILEMUSTEXIST, OFN_NOCHANGEDIR, OFN_PATHMUSTEXIST, OPENFILENAMEW};
    let wide = |s: &str| s.encode_utf16().collect::<Vec<u16>>();
    // filter pairs, each NUL-terminated, list double-NUL-terminated
    let mut filter: Vec<u16> = vec![];
    for (name, pat) in [
        ("支援的素材", "*.txt;*.md;*.markdown;*.pdf;*.png;*.jpg;*.jpeg;*.webp;*.gif;*.bmp;*.mp4;*.mov;*.mkv;*.webm;*.avi;*.m4v;*.wav;*.mp3;*.flac;*.m4a;*.ogg;*.aac;*.docx;*.html;*.htm;*.json;*.csv"),
        ("所有檔案", "*.*"),
    ] {
        filter.extend(wide(name));
        filter.push(0);
        filter.extend(wide(pat));
        filter.push(0);
    }
    filter.push(0);
    let mut title_w = wide(title);
    title_w.push(0);
    let mut buf = vec![0u16; 64 * 1024];
    let mut ofn: OPENFILENAMEW = unsafe { std::mem::zeroed() };
    ofn.lStructSize = std::mem::size_of::<OPENFILENAMEW>() as u32;
    ofn.lpstrFilter = filter.as_ptr();
    ofn.lpstrFile = buf.as_mut_ptr();
    ofn.nMaxFile = buf.len() as u32;
    ofn.lpstrTitle = title_w.as_ptr();
    ofn.Flags = OFN_EXPLORER | OFN_FILEMUSTEXIST | OFN_PATHMUSTEXIST | OFN_NOCHANGEDIR | if multi { OFN_ALLOWMULTISELECT } else { 0 };
    let ok = unsafe { GetOpenFileNameW(&mut ofn) };
    if ok == 0 {
        return Ok(vec![]); // canceled
    }
    // single: "C:\dir\file"; multi: "C:\dir\0file1\0file2\0\0"
    let parts: Vec<String> = buf.split(|c| *c == 0).take_while(|s| !s.is_empty()).map(String::from_utf16_lossy).collect();
    Ok(match parts.len() {
        0 => vec![],
        1 => parts,
        _ => parts[1..].iter().map(|f| std::path::Path::new(&parts[0]).join(f).to_string_lossy().to_string()).collect(),
    })
}

#[cfg(not(windows))]
pub fn pick_files(_title: &str, _multi: bool) -> Result<Vec<String>, String> {
    Err("檔案選擇視窗只支援 Windows".into())
}

/// Native folder picker ("開啟既有專案"). Windows: the shell folder dialog; macOS: `choose folder` (AppleScript,
/// no extra permission); elsewhere an error, and the UI falls back to typing the path. Ok(None) = canceled.
#[cfg(windows)]
pub fn pick_folder(title: &str) -> Result<Option<String>, String> {
    use windows_sys::Win32::System::Com::{CoInitializeEx, CoTaskMemFree, COINIT_APARTMENTTHREADED};
    use windows_sys::Win32::UI::Shell::{SHBrowseForFolderW, SHGetPathFromIDListW, BIF_NEWDIALOGSTYLE, BIF_RETURNONLYFSDIRS, BROWSEINFOW};
    let mut title_w: Vec<u16> = title.encode_utf16().collect();
    title_w.push(0);
    let mut name = vec![0u16; 260];
    unsafe {
        let _ = CoInitializeEx(std::ptr::null(), COINIT_APARTMENTTHREADED as _);
        let mut bi: BROWSEINFOW = std::mem::zeroed();
        bi.lpszTitle = title_w.as_ptr();
        bi.pszDisplayName = name.as_mut_ptr();
        bi.ulFlags = BIF_RETURNONLYFSDIRS | BIF_NEWDIALOGSTYLE;
        let pidl = SHBrowseForFolderW(&bi);
        if pidl.is_null() {
            return Ok(None);
        }
        let mut path = vec![0u16; 32768];
        let ok = SHGetPathFromIDListW(pidl, path.as_mut_ptr());
        CoTaskMemFree(pidl as _);
        if ok == 0 {
            return Err("無法取得資料夾路徑".into());
        }
        let n = path.iter().position(|c| *c == 0).unwrap_or(0);
        Ok(Some(String::from_utf16_lossy(&path[..n])))
    }
}

#[cfg(target_os = "macos")]
pub fn pick_folder(title: &str) -> Result<Option<String>, String> {
    let script = format!("POSIX path of (choose folder with prompt \"{}\")", title.replace('"', "'"));
    let o = std::process::Command::new("/usr/bin/osascript").args(["-e", &script]).output().map_err(|e| e.to_string())?;
    if !o.status.success() {
        return Ok(None); // canceled (osascript error -128)
    }
    let p = String::from_utf8_lossy(&o.stdout).trim().trim_end_matches('/').to_string();
    Ok((!p.is_empty()).then_some(p))
}

#[cfg(not(any(windows, target_os = "macos")))]
pub fn pick_folder(_title: &str) -> Result<Option<String>, String> {
    Err("這個平台沒有資料夾選擇視窗".into())
}
