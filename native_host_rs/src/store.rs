//! Zero-dependency atomic persistence for XENO Rust shell:
//! bookmarks (per workspace), history, session tabs, and per-origin zoom.

use std::collections::HashMap;
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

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
    pub zoom_by_origin: HashMap<String, f64>,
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
        let zoom_by_origin = Self::load_zoom_file(&root.join("zoom.tsv"));
        Self {
            root,
            bookmarks,
            history,
            zoom_by_origin,
        }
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
                if url.starts_with("http://") || url.starts_with("https://") {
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
            if !(t.url.starts_with("http://") || t.url.starts_with("https://")) {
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
}
