//! Zero-dependency atomic persistence for XENO Rust shell:
//! bookmarks (per workspace), history, downloads, settings, force-dark origins,
//! session tabs, and per-origin zoom.

use std::collections::{HashMap, HashSet};
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

pub const DEFAULT_SEARCH_ENGINE: &str = "https://www.google.com/search?q={q}";
pub const DEFAULT_HOMEPAGE: &str = "xeno://newtab";
pub const DEFAULT_AUTO_SLEEP_MINUTES: u32 = 15;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Bookmark {
    pub title: String,
    pub url: String,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct HistoryEntry {
    pub ts: u64,
    pub title: String,
    pub url: String,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct DownloadEntry {
    pub ts: u64,
    pub uri: String,
    pub path: String,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ShellSettings {
    pub search_engine: String,
    pub homepage: String,
    pub auto_sleep_minutes: u32,
}

impl Default for ShellSettings {
    fn default() -> Self {
        Self {
            search_engine: DEFAULT_SEARCH_ENGINE.to_owned(),
            homepage: DEFAULT_HOMEPAGE.to_owned(),
            auto_sleep_minutes: DEFAULT_AUTO_SLEEP_MINUTES,
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SessionTab {
    pub ws_id: String,
    pub pinned: bool,
    pub active: bool,
    pub title: String,
    pub url: String,
}

fn esc_field(s: &str) -> String {
    s.replace('\\', "\\\\")
        .replace('\t', "\\t")
        .replace('\r', "\\r")
        .replace('\n', "\\n")
}

fn unesc_field(s: &str) -> String {
    let mut out = String::with_capacity(s.len());
    let mut chars = s.chars();
    while let Some(ch) = chars.next() {
        if ch == '\\' {
            match chars.next() {
                Some('t') => out.push('\t'),
                Some('n') => out.push('\n'),
                Some('r') => out.push('\r'),
                Some('\\') => out.push('\\'),
                Some(other) => {
                    out.push('\\');
                    out.push(other);
                }
                None => out.push('\\'),
            }
        } else {
            out.push(ch);
        }
    }
    out
}

fn atomic_write(path: &Path, content: &str) -> std::io::Result<()> {
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent)?;
    }
    let tmp = path.with_extension("tmp");
    fs::write(&tmp, content.as_bytes())?;
    fs::rename(&tmp, path)
}

pub fn now_unix_secs() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0)
}

pub fn origin_key(url: &str) -> Option<String> {
    let s = url.trim();
    let low = s.to_ascii_lowercase();
    let scheme_len = if low.starts_with("https://") {
        8
    } else if low.starts_with("http://") {
        7
    } else {
        return None;
    };
    let rest = &s[scheme_len..];
    let end = rest.find(['/', '?', '#']).unwrap_or(rest.len());
    let host = rest[..end].trim().to_ascii_lowercase();
    if host.is_empty() {
        return None;
    }
    Some(format!("{}{}", &low[..scheme_len], host))
}

pub fn default_bookmarks(ws_id: &str) -> Vec<Bookmark> {
    match ws_id {
        "travail" => vec![
            Bookmark { title: "GitHub".to_owned(), url: "https://github.com/".to_owned() },
            Bookmark { title: "Docs".to_owned(), url: "https://docs.google.com/".to_owned() },
            Bookmark { title: "Calendar".to_owned(), url: "https://calendar.google.com/".to_owned() },
            Bookmark { title: "Notion".to_owned(), url: "https://www.notion.so/".to_owned() },
        ],
        "dev" => vec![
            Bookmark { title: "xeno-browser".to_owned(), url: "https://github.com/bahira/xeno-browser".to_owned() },
            Bookmark { title: "xeno".to_owned(), url: "https://github.com/bahira/xeno".to_owned() },
            Bookmark { title: "HN".to_owned(), url: "https://news.ycombinator.com/".to_owned() },
            Bookmark { title: "MDN".to_owned(), url: "https://developer.mozilla.org/".to_owned() },
        ],
        _ => vec![
            Bookmark { title: "Google".to_owned(), url: "https://www.google.com/".to_owned() },
            Bookmark { title: "X".to_owned(), url: "https://x.com/".to_owned() },
            Bookmark { title: "YouTube".to_owned(), url: "https://www.youtube.com/".to_owned() },
            Bookmark { title: "GitHub".to_owned(), url: "https://github.com/".to_owned() },
        ],
    }
}

#[derive(Debug, Clone)]
pub struct ShellStore {
    root: PathBuf,
    pub bookmarks: HashMap<String, Vec<Bookmark>>,
    pub history: Vec<HistoryEntry>,
    pub downloads: Vec<DownloadEntry>,
    pub zoom_by_origin: HashMap<String, f64>,
    pub force_dark_origins: HashSet<String>,
    pub settings: ShellSettings,
}

impl ShellStore {
    pub fn load(root: PathBuf) -> Self {
        let mut bookmarks = HashMap::new();
        for ws in ["perso", "travail", "dev"] {
            let loaded = Self::load_bookmarks_file(&root.join(format!("bookmarks_{ws}.tsv")));
            bookmarks.insert(
                ws.to_owned(),
                if loaded.is_empty() {
                    default_bookmarks(ws)
                } else {
                    loaded
                },
            );
        }
        let history = Self::load_history_file(&root.join("history.tsv"));
        let downloads = Self::load_downloads_file(&root.join("downloads.tsv"));
        let zoom_by_origin = Self::load_zoom_file(&root.join("zoom.tsv"));
        let force_dark_origins = Self::load_force_dark_file(&root.join("force_dark.tsv"));
        let settings = Self::load_settings_file(&root.join("settings.tsv"));
        Self {
            root,
            bookmarks,
            history,
            downloads,
            zoom_by_origin,
            force_dark_origins,
            settings,
        }
    }

    pub fn root_dir(&self) -> &Path {
        &self.root
    }

    fn load_bookmarks_file(path: &Path) -> Vec<Bookmark> {
        let Ok(txt) = fs::read_to_string(path) else {
            return Vec::new();
        };
        let mut out = Vec::new();
        for line in txt.lines() {
            let mut it = line.splitn(2, '\t');
            if let (Some(t), Some(u)) = (it.next(), it.next()) {
                let url = unesc_field(u);
                if url.starts_with("http://") || url.starts_with("https://") {
                    out.push(Bookmark {
                        title: unesc_field(t),
                        url,
                    });
                }
            }
        }
        out
    }

    pub fn save_bookmarks(&self, ws_id: &str) {
        let Some(list) = self.bookmarks.get(ws_id) else {
            return;
        };
        let mut buf = String::new();
        for bm in list {
            buf.push_str(&esc_field(&bm.title));
            buf.push('\t');
            buf.push_str(&esc_field(&bm.url));
            buf.push('\n');
        }
        let _ = atomic_write(&self.root.join(format!("bookmarks_{ws_id}.tsv")), &buf);
    }

    pub fn is_bookmarked(&self, ws_id: &str, url: &str) -> bool {
        self.bookmarks
            .get(ws_id)
            .is_some_and(|list| list.iter().any(|b| b.url == url))
    }

    /// Returns `true` if added, `false` if removed.
    pub fn toggle_bookmark(&mut self, ws_id: &str, title: &str, url: &str) -> bool {
        let u = url.trim();
        if !(u.starts_with("http://") || u.starts_with("https://")) {
            return false;
        }
        let list = self.bookmarks.entry(ws_id.to_owned()).or_default();
        if let Some(pos) = list.iter().position(|b| b.url == u) {
            list.remove(pos);
            self.save_bookmarks(ws_id);
            return false;
        }
        let clean_title = if title.trim().is_empty() { u } else { title.trim() };
        list.push(Bookmark {
            title: clean_title.chars().take(36).collect(),
            url: u.to_owned(),
        });
        self.save_bookmarks(ws_id);
        true
    }

    fn load_history_file(path: &Path) -> Vec<HistoryEntry> {
        let Ok(txt) = fs::read_to_string(path) else {
            return Vec::new();
        };
        let mut out = Vec::new();
        for line in txt.lines() {
            let mut it = line.splitn(3, '\t');
            if let (Some(ts_s), Some(t), Some(u)) = (it.next(), it.next(), it.next()) {
                let ts = ts_s.parse::<u64>().unwrap_or(0);
                out.push(HistoryEntry {
                    ts,
                    title: unesc_field(t),
                    url: unesc_field(u),
                });
            }
        }
        out
    }

    pub fn record_visit(&mut self, title: &str, url: &str) {
        let u = url.trim();
        if !(u.starts_with("http://") || u.starts_with("https://")) {
            return;
        }
        self.history.retain(|h| h.url != u);
        self.history.insert(
            0,
            HistoryEntry {
                ts: now_unix_secs(),
                title: title.trim().to_owned(),
                url: u.to_owned(),
            },
        );
        self.history.truncate(500);
        let mut buf = String::new();
        for h in &self.history {
            buf.push_str(&h.ts.to_string());
            buf.push('\t');
            buf.push_str(&esc_field(&h.title));
            buf.push('\t');
            buf.push_str(&esc_field(&h.url));
            buf.push('\n');
        }
        let _ = atomic_write(&self.root.join("history.tsv"), &buf);
    }

    pub fn clear_history(&mut self) {
        self.history.clear();
        let _ = atomic_write(&self.root.join("history.tsv"), "");
    }

    fn load_downloads_file(path: &Path) -> Vec<DownloadEntry> {
        let Ok(txt) = fs::read_to_string(path) else {
            return Vec::new();
        };
        let mut out = Vec::new();
        for line in txt.lines() {
            let mut it = line.splitn(3, '\t');
            if let (Some(ts_s), Some(uri), Some(p)) = (it.next(), it.next(), it.next()) {
                out.push(DownloadEntry {
                    ts: ts_s.parse::<u64>().unwrap_or(0),
                    uri: unesc_field(uri),
                    path: unesc_field(p),
                });
            }
        }
        out
    }

    pub fn record_download(&mut self, uri: &str, path: &str) {
        self.downloads.insert(
            0,
            DownloadEntry {
                ts: now_unix_secs(),
                uri: uri.trim().to_owned(),
                path: path.trim().to_owned(),
            },
        );
        self.downloads.truncate(200);
        self.save_downloads();
    }

    pub fn clear_downloads(&mut self) {
        self.downloads.clear();
        self.save_downloads();
    }

    fn save_downloads(&self) {
        let mut buf = String::new();
        for d in &self.downloads {
            buf.push_str(&d.ts.to_string());
            buf.push('\t');
            buf.push_str(&esc_field(&d.uri));
            buf.push('\t');
            buf.push_str(&esc_field(&d.path));
            buf.push('\n');
        }
        let _ = atomic_write(&self.root.join("downloads.tsv"), &buf);
    }

    fn load_force_dark_file(path: &Path) -> HashSet<String> {
        let Ok(txt) = fs::read_to_string(path) else {
            return HashSet::new();
        };
        txt.lines()
            .map(str::trim)
            .filter(|l| !l.is_empty())
            .map(unesc_field)
            .collect()
    }

    pub fn is_force_dark(&self, url: &str) -> bool {
        origin_key(url)
            .is_some_and(|k| self.force_dark_origins.contains(&k))
    }

    /// Toggles force-dark for `url`'s origin. Returns the new enabled state.
    pub fn toggle_force_dark(&mut self, url: &str, persist: bool) -> bool {
        let Some(k) = origin_key(url) else {
            return false;
        };
        let enabled = if self.force_dark_origins.remove(&k) {
            false
        } else {
            self.force_dark_origins.insert(k);
            true
        };
        if persist {
            self.save_force_dark();
        }
        enabled
    }

    fn save_force_dark(&self) {
        let mut keys: Vec<&String> = self.force_dark_origins.iter().collect();
        keys.sort();
        let mut buf = String::new();
        for k in keys {
            buf.push_str(&esc_field(k));
            buf.push('\n');
        }
        let _ = atomic_write(&self.root.join("force_dark.tsv"), &buf);
    }

    fn load_settings_file(path: &Path) -> ShellSettings {
        let mut settings = ShellSettings::default();
        let Ok(txt) = fs::read_to_string(path) else {
            return settings;
        };
        for line in txt.lines() {
            let mut it = line.splitn(2, '\t');
            if let (Some(k), Some(v)) = (it.next(), it.next()) {
                let val = unesc_field(v);
                match k {
                    "search_engine" if !val.trim().is_empty() => {
                        settings.search_engine = val;
                    }
                    "homepage" if !val.trim().is_empty() => {
                        settings.homepage = val;
                    }
                    "auto_sleep_minutes" => {
                        if let Ok(m) = val.trim().parse::<u32>() {
                            settings.auto_sleep_minutes = m.clamp(0, 240);
                        }
                    }
                    _ => {}
                }
            }
        }
        settings
    }

    pub fn save_settings(&self) {
        let buf = format!(
            "search_engine\t{}\nhomepage\t{}\nauto_sleep_minutes\t{}\n",
            esc_field(&self.settings.search_engine),
            esc_field(&self.settings.homepage),
            self.settings.auto_sleep_minutes,
        );
        let _ = atomic_write(&self.root.join("settings.tsv"), &buf);
    }

    fn load_zoom_file(path: &Path) -> HashMap<String, f64> {
        let Ok(txt) = fs::read_to_string(path) else {
            return HashMap::new();
        };
        let mut map = HashMap::new();
        for line in txt.lines() {
            let mut it = line.splitn(2, '\t');
            if let (Some(orig), Some(z_s)) = (it.next(), it.next()) {
                if let Ok(z) = z_s.parse::<f64>() {
                    if (0.25..=5.0).contains(&z) {
                        map.insert(unesc_field(orig), z);
                    }
                }
            }
        }
        map
    }

    pub fn get_zoom(&self, url: &str) -> f64 {
        origin_key(url)
            .and_then(|k| self.zoom_by_origin.get(&k).copied())
            .unwrap_or(1.0)
    }

    pub fn set_zoom(&mut self, url: &str, zoom: f64) -> f64 {
        let clamped = zoom.clamp(0.25, 5.0);
        let rounded = (clamped * 100.0).round() / 100.0;
        if let Some(k) = origin_key(url) {
            if (rounded - 1.0).abs() < 0.001 {
                self.zoom_by_origin.remove(&k);
            } else {
                self.zoom_by_origin.insert(k, rounded);
            }
            let mut buf = String::new();
            for (o, z) in &self.zoom_by_origin {
                buf.push_str(&esc_field(o));
                buf.push('\t');
                buf.push_str(&format!("{z:.2}"));
                buf.push('\n');
            }
            let _ = atomic_write(&self.root.join("zoom.tsv"), &buf);
        }
        rounded
    }

    pub fn load_session(&self) -> Vec<SessionTab> {
        let Ok(txt) = fs::read_to_string(self.root.join("session.tsv")) else {
            return Vec::new();
        };
        let mut out = Vec::new();
        for line in txt.lines() {
            let parts: Vec<&str> = line.splitn(5, '\t').collect();
            if parts.len() == 5 {
                let url = unesc_field(parts[4]);
                if url.starts_with("http://")
                    || url.starts_with("https://")
                    || url == "xeno://newtab"
                {
                    out.push(SessionTab {
                        ws_id: parts[0].to_owned(),
                        pinned: parts[1] == "1",
                        active: parts[2] == "1",
                        title: unesc_field(parts[3]),
                        url,
                    });
                }
            }
        }
        out
    }

    pub fn save_session(&self, tabs: &[SessionTab]) {
        let mut buf = String::new();
        for t in tabs.iter().take(64) {
            if !(t.url.starts_with("http://")
                || t.url.starts_with("https://")
                || t.url == "xeno://newtab")
            {
                continue;
            }
            buf.push_str(&t.ws_id);
            buf.push('\t');
            buf.push(if t.pinned { '1' } else { '0' });
            buf.push('\t');
            buf.push(if t.active { '1' } else { '0' });
            buf.push('\t');
            buf.push_str(&esc_field(&t.title));
            buf.push('\t');
            buf.push_str(&esc_field(&t.url));
            buf.push('\n');
        }
        let _ = atomic_write(&self.root.join("session.tsv"), &buf);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn store_roundtrip_bookmarks_history_zoom_and_session() {
        let dir = std::env::temp_dir().join(format!("xeno_rs_store_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        let mut s = ShellStore::load(dir.clone());
        assert!(!s.bookmarks["perso"].is_empty());

        let added = s.toggle_bookmark("dev", "My\tSite\n1", "https://example.com/a");
        assert!(added);
        assert!(s.is_bookmarked("dev", "https://example.com/a"));

        s.record_visit("Example", "https://example.com/a");
        let z = s.set_zoom("https://example.com/path", 1.3);
        assert!((z - 1.3).abs() < 0.001);

        s.save_session(&[SessionTab {
            ws_id: "dev".to_owned(),
            pinned: true,
            active: true,
            title: "Example".to_owned(),
            url: "https://example.com/a".to_owned(),
        }]);

        let s2 = ShellStore::load(dir.clone());
        assert!(s2.is_bookmarked("dev", "https://example.com/a"));
        assert!(s2.bookmarks["dev"].iter().any(|b| b.title == "My\tSite\n1"));
        assert_eq!(s2.history[0].url, "https://example.com/a");
        assert!((s2.get_zoom("https://example.com/other") - 1.3).abs() < 0.001);
        let sess = s2.load_session();
        assert_eq!(sess.len(), 1);
        assert!(sess[0].pinned && sess[0].active);

        assert!(!s.toggle_bookmark("dev", "My", "https://example.com/a"));
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn origin_key_normalizes_cleanly() {
        assert_eq!(
            origin_key("https://GitHub.com/bahira/xeno?x=1#top"),
            Some("https://github.com".to_owned())
        );
        assert_eq!(origin_key("javascript:alert(1)"), None);
    }

    #[test]
    fn store_persists_settings_and_downloads() {
        let dir = std::env::temp_dir().join(format!("xeno_rs_store_v8_set_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        let mut s = ShellStore::load(dir.clone());
        s.settings.search_engine = "https://duckduckgo.com/?q={q}".to_owned();
        s.settings.homepage = "https://github.com/bahira/xeno-browser".to_owned();
        s.settings.auto_sleep_minutes = 7;
        s.save_settings();
        s.record_download("https://example.com/a.zip", "C:\\Downloads\\a.zip");

        let s2 = ShellStore::load(dir.clone());
        assert_eq!(s2.settings.search_engine, "https://duckduckgo.com/?q={q}");
        assert_eq!(s2.settings.auto_sleep_minutes, 7);
        assert_eq!(s2.downloads.len(), 1);
        assert_eq!(s2.downloads[0].uri, "https://example.com/a.zip");

        let mut s3 = s2;
        s3.clear_downloads();
        assert!(ShellStore::load(dir.clone()).downloads.is_empty());
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn store_persists_force_dark_and_clears_history() {
        let dir = std::env::temp_dir().join(format!("xeno_rs_store_v8_dk_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        let mut s = ShellStore::load(dir.clone());
        assert!(s.toggle_force_dark("https://example.com/page", true));
        assert!(s.is_force_dark("https://example.com/other"));
        s.record_visit("Ex", "https://example.com/page");

        let mut s2 = ShellStore::load(dir.clone());
        assert!(s2.is_force_dark("https://example.com/"));
        assert_eq!(s2.history.len(), 1);
        s2.clear_history();
        assert!(ShellStore::load(dir.clone()).history.is_empty());
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn store_session_accepts_xeno_newtab() {
        let dir = std::env::temp_dir().join(format!("xeno_rs_store_v8_ntp_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        let s = ShellStore::load(dir.clone());
        s.save_session(&[SessionTab {
            ws_id: "perso".to_owned(),
            pinned: false,
            active: true,
            title: "New Tab".to_owned(),
            url: "xeno://newtab".to_owned(),
        }]);
        let loaded = s.load_session();
        assert_eq!(loaded.len(), 1);
        assert_eq!(loaded[0].url, "xeno://newtab");
        let _ = fs::remove_dir_all(&dir);
    }
}
