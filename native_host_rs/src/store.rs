//! Zero-dependency atomic persistence with `.bak` crash recovery for XENO Rust shell:
//! bookmarks (per workspace), history (with visit counts for frecency), downloads,
//! settings, force-dark origins, session tabs, per-origin zoom, never-sleep whitelist,
//! per-site adblock allowlist, reading list, named session snapshots, and domain notes.

use std::collections::{HashMap, HashSet};
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

pub const DEFAULT_SEARCH_ENGINE: &str = "https://www.google.com/search?q={q}";
pub const DEFAULT_HOMEPAGE: &str = "xeno://newtab";
pub const DEFAULT_AUTO_SLEEP_MINUTES: u32 = 15;
pub const DEFAULT_COOKIE_AUTO_REJECT: bool = true;
pub const DEFAULT_FINGERPRINT_GUARD: bool = false;
pub const DEFAULT_THEME: &str = "obsidian";
pub const DEFAULT_RTL_UI: bool = false;
pub const DEFAULT_UI_DENSITY: &str = "normal";
pub const DEFAULT_COMPOSITOR: &str = "auto";
pub const MAX_WINDOW_RECTS: usize = 32;
pub const DEFAULT_NEVER_SLEEP_HOSTS: [&str; 5] = [
    "localhost",
    "127.0.0.1",
    "[::1]",
    "meet.google.com",
    "discord.com",
];

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Bookmark {
    pub title: String,
    pub url: String,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct HistoryEntry {
    pub ts: u64,
    pub visits: u32,
    pub title: String,
    pub url: String,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ReadingItem {
    pub ts: u64,
    pub title: String,
    pub url: String,
    pub read: bool,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SessionSnapshot {
    pub name: String,
    pub created_ts: u64,
    pub tabs: Vec<SessionTab>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct DownloadEntry {
    pub ts: u64,
    pub uri: String,
    pub path: String,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct WindowRect {
    pub left: i32,
    pub top: i32,
    pub right: i32,
    pub bottom: i32,
}

impl WindowRect {
    pub const fn width(self) -> i32 {
        self.right.saturating_sub(self.left)
    }

    pub const fn height(self) -> i32 {
        self.bottom.saturating_sub(self.top)
    }
}

/// Computes a deterministic, order-independent FNV-1a 64-bit hash for a multi-monitor topology.
pub fn compute_topology_hash(monitors: &[(i32, i32, i32, i32)]) -> u64 {
    let mut sorted = monitors.to_vec();
    sorted.sort_unstable();
    let mut hash: u64 = 0xcbf2_9ce4_8422_2325;
    for (l, t, r, b) in sorted {
        for coord in [l, t, r, b] {
            for byte in coord.to_le_bytes() {
                hash ^= u64::from(byte);
                hash = hash.wrapping_mul(0x0100_0000_01b3);
            }
        }
        hash ^= 0xff;
        hash = hash.wrapping_mul(0x0100_0000_01b3);
    }
    hash
}

pub fn format_topology_key(monitors: &[(i32, i32, i32, i32)]) -> String {
    format!("{:016x}", compute_topology_hash(monitors))
}

pub const fn is_valid_window_rect(r: WindowRect) -> bool {
    r.left > -16_000
        && r.top > -16_000
        && r.right <= 32_768
        && r.bottom <= 32_768
        && r.width() >= 320
        && r.height() >= 200
}

/// Ensures a saved window rect stays visible within the current monitor topology.
pub fn clamp_rect_to_monitors(rect: WindowRect, monitors: &[(i32, i32, i32, i32)]) -> WindowRect {
    let Some(&(ml, mt, mr, mb)) = monitors.first() else {
        return rect;
    };
    let cx = rect.left.saturating_add(rect.width() / 2);
    let cy = rect.top.saturating_add(rect.height() / 2);
    let visible = monitors
        .iter()
        .any(|&(l, t, r, b)| cx >= l && cx < r && cy >= t && cy < b);
    if visible {
        return rect;
    }
    let mw = (mr - ml).max(320);
    let mh = (mb - mt).max(200);
    let w = rect.width().clamp(320, mw);
    let h = rect.height().clamp(200, mh);
    let left = ml + (mw - w) / 2;
    let top = mt + (mh - h) / 2;
    WindowRect {
        left,
        top,
        right: left + w,
        bottom: top + h,
    }
}

pub fn normalize_theme_name(raw: &str) -> &'static str {
    match raw.trim().to_ascii_lowercase().as_str() {
        "amoled" | "black" => "amoled",
        "high_contrast" | "high-contrast" | "hc" => "high_contrast",
        "system" | "accent" => "system",
        _ => DEFAULT_THEME,
    }
}

pub fn normalize_ui_density(raw: &str) -> &'static str {
    match raw.trim().to_ascii_lowercase().as_str() {
        "compact" => "compact",
        "touch" => "touch",
        _ => DEFAULT_UI_DENSITY,
    }
}

pub fn normalize_compositor(raw: &str) -> &'static str {
    match raw.trim().to_ascii_lowercase().as_str() {
        "d2d" | "direct2d" => "d2d",
        "gdi" => "gdi",
        _ => DEFAULT_COMPOSITOR,
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ShellSettings {
    pub search_engine: String,
    pub homepage: String,
    pub auto_sleep_minutes: u32,
    pub cookie_auto_reject: bool,
    pub fingerprint_guard: bool,
    pub theme: String,
    pub rtl_ui: bool,
    pub ui_density: String,
    pub compositor: String,
}

impl Default for ShellSettings {
    fn default() -> Self {
        Self {
            search_engine: DEFAULT_SEARCH_ENGINE.to_owned(),
            homepage: DEFAULT_HOMEPAGE.to_owned(),
            auto_sleep_minutes: DEFAULT_AUTO_SLEEP_MINUTES,
            cookie_auto_reject: DEFAULT_COOKIE_AUTO_REJECT,
            fingerprint_guard: DEFAULT_FINGERPRINT_GUARD,
            theme: DEFAULT_THEME.to_owned(),
            rtl_ui: DEFAULT_RTL_UI,
            ui_density: DEFAULT_UI_DENSITY.to_owned(),
            compositor: DEFAULT_COMPOSITOR.to_owned(),
        }
    }
}

fn parse_setting_bool(raw: &str) -> Option<bool> {
    match raw.trim().to_ascii_lowercase().as_str() {
        "1" | "true" | "yes" | "on" => Some(true),
        "0" | "false" | "no" | "off" => Some(false),
        _ => None,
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

fn bak_path(path: &Path) -> PathBuf {
    let mut name = path.as_os_str().to_os_string();
    name.push(".bak");
    PathBuf::from(name)
}

fn is_valid_text_payload(bytes: &[u8]) -> Option<String> {
    if bytes.contains(&0) {
        return None;
    }
    String::from_utf8(bytes.to_vec()).ok()
}

fn atomic_write(path: &Path, content: &str) -> std::io::Result<()> {
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent)?;
    }
    if let Ok(existing) = fs::read(path) {
        if !existing.is_empty() && is_valid_text_payload(&existing).is_some() {
            let bak = bak_path(path);
            let bak_tmp = bak.with_extension("bak.tmp");
            if fs::write(&bak_tmp, &existing).is_ok() {
                let _ = fs::rename(&bak_tmp, &bak);
            }
        }
    }
    let tmp = path.with_extension("tmp");
    fs::write(&tmp, content.as_bytes())?;
    fs::rename(&tmp, path)
}

fn read_text_with_recovery(path: &Path) -> (Option<String>, bool) {
    if let Ok(bytes) = fs::read(path) {
        if let Some(txt) = is_valid_text_payload(&bytes) {
            return (Some(txt), false);
        }
    }
    let bak = bak_path(path);
    if let Ok(bak_bytes) = fs::read(&bak) {
        if let Some(txt) = is_valid_text_payload(&bak_bytes) {
            let tmp = path.with_extension("tmp");
            if fs::write(&tmp, txt.as_bytes()).is_ok() {
                let _ = fs::rename(&tmp, path);
            }
            return (Some(txt), true);
        }
    }
    (None, false)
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

/// Extracts lowercase hostname (preserving `[::1]` for IPv6, stripping port).
pub fn extract_host(url: &str) -> Option<String> {
    let s = url.trim();
    let low = s.to_ascii_lowercase();
    let rest = if low.starts_with("https://") {
        &s[8..]
    } else if low.starts_with("http://") {
        &s[7..]
    } else {
        return None;
    };
    let end = rest.find(['/', '?', '#']).unwrap_or(rest.len());
    let authority = rest[..end].trim();
    // Strip optional userinfo (`user:pass@host`)
    let host_port = authority.rsplit_once('@').map(|(_, h)| h).unwrap_or(authority);
    if host_port.is_empty() {
        return None;
    }
    if host_port.starts_with('[') {
        let close = host_port.find(']')?;
        return Some(host_port[..=close].to_ascii_lowercase());
    }
    let host = host_port.split(':').next().unwrap_or(host_port).trim();
    if host.is_empty() {
        return None;
    }
    Some(host.to_ascii_lowercase())
}

fn normalize_host_entry(raw: &str) -> Option<String> {
    let s = raw.trim().to_ascii_lowercase();
    if s.is_empty() {
        return None;
    }
    if s.starts_with("http://") || s.starts_with("https://") {
        return extract_host(&s);
    }
    if s.starts_with('[') {
        let close = s.find(']')?;
        return Some(s[..=close].to_owned());
    }
    let host = s
        .split('/')
        .next()
        .unwrap_or(&s)
        .split(':')
        .next()
        .unwrap_or(&s)
        .trim();
    (!host.is_empty()).then(|| host.to_owned())
}

fn host_matches_domain(host: &str, domain: &str) -> bool {
    let h = host.to_ascii_lowercase();
    let d = domain.to_ascii_lowercase();
    h == d || h.ends_with(&format!(".{d}"))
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

pub fn permission_kind_label(kind: i32) -> &'static str {
    match kind {
        1 => "Microphone",
        2 => "Camera",
        3 => "Geolocation",
        4 => "Notifications",
        5 => "Other Sensors",
        6 => "Clipboard Read",
        7 => "Multiple Downloads",
        8 => "File Read/Write",
        9 => "Autoplay",
        10 => "Local Fonts",
        11 => "MIDI SysEx",
        12 => "Window Management",
        13 => "Persistent Storage",
        14 => "Local Network",
        15 => "Loopback Network",
        _ => "Unknown Permission",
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
    pub never_sleep_hosts: HashSet<String>,
    pub adblock_paused_hosts: HashSet<String>,
    pub reading_list: Vec<ReadingItem>,
    pub snapshots: Vec<SessionSnapshot>,
    pub domain_notes: HashMap<String, String>,
    pub permissions: HashMap<(String, i32), i32>,
    pub window_rects: HashMap<String, WindowRect>,
    pub settings: ShellSettings,
    pub recovered_files: usize,
}

impl ShellStore {
    pub fn load(root: PathBuf) -> Self {
        let mut recovered = 0_usize;
        let mut bookmarks = HashMap::new();
        for ws in ["perso", "travail", "dev"] {
            let (loaded, rec) = Self::load_bookmarks_file(&root.join(format!("bookmarks_{ws}.tsv")));
            if rec {
                recovered += 1;
            }
            bookmarks.insert(
                ws.to_owned(),
                if loaded.is_empty() {
                    default_bookmarks(ws)
                } else {
                    loaded
                },
            );
        }
        let (history, r_h) = Self::load_history_file(&root.join("history.tsv"));
        let (downloads, r_d) = Self::load_downloads_file(&root.join("downloads.tsv"));
        let (zoom_by_origin, r_z) = Self::load_zoom_file(&root.join("zoom.tsv"));
        let (force_dark_origins, r_fd) = Self::load_force_dark_file(&root.join("force_dark.tsv"));
        let (never_sleep_hosts, r_ns) = Self::load_never_sleep_file(&root.join("never_sleep.tsv"));
        let (adblock_paused_hosts, r_ab) = Self::load_host_set_file(&root.join("adblock_allowlist.tsv"));
        let (reading_list, r_rl) = Self::load_reading_list_file(&root.join("reading_list.tsv"));
        let (snapshots, r_sn) = Self::load_snapshots_file(&root.join("snapshots.tsv"));
        let (domain_notes, r_dn) = Self::load_domain_notes_file(&root.join("domain_notes.tsv"));
        let (permissions, r_pm) = Self::load_permissions_file(&root.join("permissions.tsv"));
        let (window_rects, r_wr) = Self::load_window_rects_file(&root.join("window_rects.tsv"));
        let (settings, r_st) = Self::load_settings_file(&root.join("settings.tsv"));
        for flag in [r_h, r_d, r_z, r_fd, r_ns, r_ab, r_rl, r_sn, r_dn, r_pm, r_wr, r_st] {
            if flag {
                recovered += 1;
            }
        }
        Self {
            root,
            bookmarks,
            history,
            downloads,
            zoom_by_origin,
            force_dark_origins,
            never_sleep_hosts,
            adblock_paused_hosts,
            reading_list,
            snapshots,
            domain_notes,
            permissions,
            window_rects,
            settings,
            recovered_files: recovered,
        }
    }

    /// Returns `(primary_files_present, valid_bak_files_present)`.
    pub fn bak_health(&self) -> (usize, usize) {
        let names = [
            "bookmarks_perso.tsv",
            "bookmarks_travail.tsv",
            "bookmarks_dev.tsv",
            "history.tsv",
            "downloads.tsv",
            "zoom.tsv",
            "force_dark.tsv",
            "never_sleep.tsv",
            "adblock_allowlist.tsv",
            "reading_list.tsv",
            "snapshots.tsv",
            "domain_notes.tsv",
            "permissions.tsv",
            "window_rects.tsv",
            "settings.tsv",
            "session.tsv",
        ];
        let mut primary_ok = 0_usize;
        let mut bak_ok = 0_usize;
        for name in names {
            let p = self.root.join(name);
            if let Ok(b) = fs::read(&p) {
                if is_valid_text_payload(&b).is_some() {
                    primary_ok += 1;
                }
            }
            let bp = bak_path(&p);
            if let Ok(b) = fs::read(&bp) {
                if is_valid_text_payload(&b).is_some() {
                    bak_ok += 1;
                }
            }
        }
        (primary_ok, bak_ok)
    }

    pub fn root_dir(&self) -> &Path {
        &self.root
    }

    fn load_bookmarks_file(path: &Path) -> (Vec<Bookmark>, bool) {
        let (Some(txt), rec) = read_text_with_recovery(path) else {
            return (Vec::new(), false);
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
        (out, rec)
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

    fn load_history_file(path: &Path) -> (Vec<HistoryEntry>, bool) {
        let (Some(txt), rec) = read_text_with_recovery(path) else {
            return (Vec::new(), false);
        };
        let mut out = Vec::new();
        for line in txt.lines() {
            let parts: Vec<&str> = line.splitn(4, '\t').collect();
            if parts.len() == 4 {
                let ts = parts[0].parse::<u64>().unwrap_or(0);
                let visits = parts[1].parse::<u32>().unwrap_or(1).max(1);
                out.push(HistoryEntry {
                    ts,
                    visits,
                    title: unesc_field(parts[2]),
                    url: unesc_field(parts[3]),
                });
            } else if parts.len() == 3 {
                let ts = parts[0].parse::<u64>().unwrap_or(0);
                out.push(HistoryEntry {
                    ts,
                    visits: 1,
                    title: unesc_field(parts[1]),
                    url: unesc_field(parts[2]),
                });
            }
        }
        (out, rec)
    }

    pub fn record_visit(&mut self, title: &str, url: &str) {
        let u = url.trim();
        if !(u.starts_with("http://") || u.starts_with("https://")) {
            return;
        }
        let prev_visits = self
            .history
            .iter()
            .find(|h| h.url == u)
            .map(|h| h.visits)
            .unwrap_or(0);
        self.history.retain(|h| h.url != u);
        self.history.insert(
            0,
            HistoryEntry {
                ts: now_unix_secs(),
                visits: prev_visits.saturating_add(1),
                title: title.trim().to_owned(),
                url: u.to_owned(),
            },
        );
        self.history.truncate(500);
        let mut buf = String::new();
        for h in &self.history {
            buf.push_str(&h.ts.to_string());
            buf.push('\t');
            buf.push_str(&h.visits.to_string());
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

    fn load_downloads_file(path: &Path) -> (Vec<DownloadEntry>, bool) {
        let (Some(txt), rec) = read_text_with_recovery(path) else {
            return (Vec::new(), false);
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
        (out, rec)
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

    fn load_force_dark_file(path: &Path) -> (HashSet<String>, bool) {
        Self::load_host_set_file(path)
    }

    fn load_host_set_file(path: &Path) -> (HashSet<String>, bool) {
        let (Some(txt), rec) = read_text_with_recovery(path) else {
            return (HashSet::new(), false);
        };
        let set = txt
            .lines()
            .map(str::trim)
            .filter(|l| !l.is_empty())
            .map(unesc_field)
            .collect();
        (set, rec)
    }

    fn save_host_set(&self, filename: &str, set: &HashSet<String>) {
        let mut keys: Vec<&String> = set.iter().collect();
        keys.sort();
        let mut buf = String::new();
        for k in keys {
            buf.push_str(&esc_field(k));
            buf.push('\n');
        }
        let _ = atomic_write(&self.root.join(filename), &buf);
    }

    fn load_never_sleep_file(path: &Path) -> (HashSet<String>, bool) {
        let (Some(txt), rec) = read_text_with_recovery(path) else {
            let defaults = DEFAULT_NEVER_SLEEP_HOSTS
                .iter()
                .map(|s| (*s).to_owned())
                .collect();
            return (defaults, false);
        };
        let set: HashSet<String> = txt
            .lines()
            .filter_map(|l| normalize_host_entry(&unesc_field(l)))
            .collect();
        (set, rec)
    }

    pub fn is_never_sleep(&self, url: &str) -> bool {
        let Some(host) = extract_host(url) else {
            return false;
        };
        self.never_sleep_hosts
            .iter()
            .any(|d| host_matches_domain(&host, d))
    }

    #[cfg(test)]
    pub fn add_never_sleep(&mut self, host_or_url: &str) -> bool {
        let Some(h) = normalize_host_entry(host_or_url) else {
            return false;
        };
        let inserted = self.never_sleep_hosts.insert(h);
        if inserted {
            self.save_host_set("never_sleep.tsv", &self.never_sleep_hosts);
        }
        inserted
    }

    #[cfg(test)]
    pub fn remove_never_sleep(&mut self, host_or_url: &str) -> bool {
        let Some(h) = normalize_host_entry(host_or_url) else {
            return false;
        };
        let removed = self.never_sleep_hosts.remove(&h);
        if removed {
            self.save_host_set("never_sleep.tsv", &self.never_sleep_hosts);
        }
        removed
    }

    pub fn is_adblock_paused(&self, url: &str) -> bool {
        let Some(host) = extract_host(url) else {
            return false;
        };
        self.adblock_paused_hosts
            .iter()
            .any(|d| host_matches_domain(&host, d))
    }

    /// Toggles per-site adblock pause/allowlist for `url`'s host. Returns `true` if now paused.
    pub fn toggle_adblock_paused(&mut self, url: &str) -> bool {
        let Some(host) = extract_host(url) else {
            return false;
        };
        let paused = if self.adblock_paused_hosts.remove(&host) {
            false
        } else {
            self.adblock_paused_hosts.insert(host);
            true
        };
        self.save_host_set("adblock_allowlist.tsv", &self.adblock_paused_hosts);
        paused
    }

    fn load_reading_list_file(path: &Path) -> (Vec<ReadingItem>, bool) {
        let (Some(txt), rec) = read_text_with_recovery(path) else {
            return (Vec::new(), false);
        };
        let mut out = Vec::new();
        for line in txt.lines() {
            let parts: Vec<&str> = line.splitn(4, '\t').collect();
            if parts.len() == 4 {
                let url = unesc_field(parts[3]);
                if url.starts_with("http://") || url.starts_with("https://") {
                    out.push(ReadingItem {
                        ts: parts[0].parse::<u64>().unwrap_or(0),
                        read: parts[1] == "1",
                        title: unesc_field(parts[2]),
                        url,
                    });
                }
            }
        }
        (out, rec)
    }

    pub fn add_reading_item(&mut self, title: &str, url: &str) -> bool {
        let u = url.trim();
        if !(u.starts_with("http://") || u.starts_with("https://")) {
            return false;
        }
        if self.reading_list.iter().any(|r| r.url == u) {
            return false;
        }
        let clean_title = if title.trim().is_empty() { u } else { title.trim() };
        self.reading_list.insert(
            0,
            ReadingItem {
                ts: now_unix_secs(),
                title: clean_title.chars().take(120).collect(),
                url: u.to_owned(),
                read: false,
            },
        );
        self.reading_list.truncate(200);
        self.save_reading_list();
        true
    }

    pub fn toggle_reading_done(&mut self, idx: usize) -> Option<bool> {
        let item = self.reading_list.get_mut(idx)?;
        item.read = !item.read;
        let state = item.read;
        self.save_reading_list();
        Some(state)
    }

    pub fn remove_reading_item(&mut self, idx: usize) -> Option<ReadingItem> {
        if idx >= self.reading_list.len() {
            return None;
        }
        let item = self.reading_list.remove(idx);
        self.save_reading_list();
        Some(item)
    }

    fn save_reading_list(&self) {
        let mut buf = String::new();
        for r in &self.reading_list {
            buf.push_str(&r.ts.to_string());
            buf.push('\t');
            buf.push(if r.read { '1' } else { '0' });
            buf.push('\t');
            buf.push_str(&esc_field(&r.title));
            buf.push('\t');
            buf.push_str(&esc_field(&r.url));
            buf.push('\n');
        }
        let _ = atomic_write(&self.root.join("reading_list.tsv"), &buf);
    }

    fn load_snapshots_file(path: &Path) -> (Vec<SessionSnapshot>, bool) {
        let (Some(txt), rec) = read_text_with_recovery(path) else {
            return (Vec::new(), false);
        };
        let mut out: Vec<SessionSnapshot> = Vec::new();
        for line in txt.lines() {
            let parts: Vec<&str> = line.splitn(7, '\t').collect();
            if parts.len() == 7 {
                let name = unesc_field(parts[0]);
                let created_ts = parts[1].parse::<u64>().unwrap_or(0);
                let url = unesc_field(parts[6]);
                if !(url.starts_with("http://")
                    || url.starts_with("https://")
                    || url == "xeno://newtab")
                {
                    continue;
                }
                let tab = SessionTab {
                    ws_id: parts[2].to_owned(),
                    pinned: parts[3] == "1",
                    active: parts[4] == "1",
                    title: unesc_field(parts[5]),
                    url,
                };
                if let Some(snap) = out.iter_mut().find(|s| s.name == name) {
                    snap.tabs.push(tab);
                } else {
                    out.push(SessionSnapshot {
                        name,
                        created_ts,
                        tabs: vec![tab],
                    });
                }
            }
        }
        (out, rec)
    }

    pub fn save_snapshot(&mut self, name: &str, tabs: &[SessionTab]) -> bool {
        let clean = name.trim();
        if clean.is_empty() || tabs.is_empty() {
            return false;
        }
        let filtered: Vec<SessionTab> = tabs
            .iter()
            .filter(|t| {
                t.url.starts_with("http://")
                    || t.url.starts_with("https://")
                    || t.url == "xeno://newtab"
            })
            .take(64)
            .cloned()
            .collect();
        if filtered.is_empty() {
            return false;
        }
        self.snapshots.retain(|s| s.name != clean);
        self.snapshots.insert(
            0,
            SessionSnapshot {
                name: clean.chars().take(64).collect(),
                created_ts: now_unix_secs(),
                tabs: filtered,
            },
        );
        self.snapshots.truncate(32);
        self.save_snapshots_file();
        true
    }

    pub fn delete_snapshot(&mut self, idx: usize) -> bool {
        if idx >= self.snapshots.len() {
            return false;
        }
        self.snapshots.remove(idx);
        self.save_snapshots_file();
        true
    }

    fn save_snapshots_file(&self) {
        let mut buf = String::new();
        for s in &self.snapshots {
            for t in &s.tabs {
                buf.push_str(&esc_field(&s.name));
                buf.push('\t');
                buf.push_str(&s.created_ts.to_string());
                buf.push('\t');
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
        }
        let _ = atomic_write(&self.root.join("snapshots.tsv"), &buf);
    }

    fn load_domain_notes_file(path: &Path) -> (HashMap<String, String>, bool) {
        let (Some(txt), rec) = read_text_with_recovery(path) else {
            return (HashMap::new(), false);
        };
        let mut map = HashMap::new();
        for line in txt.lines() {
            let mut it = line.splitn(2, '\t');
            if let (Some(h), Some(n)) = (it.next(), it.next()) {
                let host = unesc_field(h).to_ascii_lowercase();
                let note = unesc_field(n);
                if !host.is_empty() && !note.is_empty() {
                    map.insert(host, note);
                }
            }
        }
        (map, rec)
    }

    pub fn get_domain_note(&self, url: &str) -> &str {
        extract_host(url)
            .and_then(|h| self.domain_notes.get(&h))
            .map(String::as_str)
            .unwrap_or("")
    }

    pub fn set_domain_note(&mut self, url: &str, note: &str) -> bool {
        let Some(host) = extract_host(url) else {
            return false;
        };
        if note.trim().is_empty() {
            self.domain_notes.remove(&host);
        } else {
            self.domain_notes.insert(host, note.to_owned());
        }
        self.save_domain_notes();
        true
    }

    fn save_domain_notes(&self) {
        let mut keys: Vec<&String> = self.domain_notes.keys().collect();
        keys.sort();
        let mut buf = String::new();
        for k in keys {
            if let Some(v) = self.domain_notes.get(k) {
                buf.push_str(&esc_field(k));
                buf.push('\t');
                buf.push_str(&esc_field(v));
                buf.push('\n');
            }
        }
        let _ = atomic_write(&self.root.join("domain_notes.tsv"), &buf);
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

    pub fn clear_domain_notes(&mut self) {
        self.domain_notes.clear();
        let _ = atomic_write(&self.root.join("domain_notes.tsv"), "");
    }

    fn load_permissions_file(path: &Path) -> (HashMap<(String, i32), i32>, bool) {
        let (Some(txt), rec) = read_text_with_recovery(path) else {
            return (HashMap::new(), false);
        };
        let mut map = HashMap::new();
        for line in txt.lines() {
            let parts: Vec<&str> = line.splitn(3, '\t').collect();
            if parts.len() == 3 {
                let raw_orig = unesc_field(parts[0]);
                if let (Some(orig), Ok(kind), Ok(dec)) = (
                    origin_key(&raw_orig),
                    parts[1].trim().parse::<i32>(),
                    parts[2].trim().parse::<i32>(),
                ) {
                    if kind > 0 && (dec == 1 || dec == 2) {
                        map.insert((orig, kind), dec);
                    }
                }
            }
        }
        (map, rec)
    }

    fn save_permissions(&self) {
        let mut entries: Vec<(&(String, i32), &i32)> = self.permissions.iter().collect();
        entries.sort_by(|a, b| a.0.cmp(b.0));
        let mut buf = String::new();
        for ((orig, kind), dec) in entries {
            buf.push_str(&esc_field(orig));
            buf.push('\t');
            buf.push_str(&kind.to_string());
            buf.push('\t');
            buf.push_str(&dec.to_string());
            buf.push('\n');
        }
        let _ = atomic_write(&self.root.join("permissions.tsv"), &buf);
    }

    pub fn get_permission(&self, url: &str, kind: i32) -> Option<i32> {
        if kind <= 0 {
            return None;
        }
        let orig = origin_key(url)?;
        self.permissions.get(&(orig, kind)).copied()
    }

    pub fn set_permission(&mut self, url: &str, kind: i32, decision: i32) -> bool {
        if kind <= 0 {
            return false;
        }
        let Some(orig) = origin_key(url) else {
            return false;
        };
        match decision {
            1 | 2 => {
                self.permissions.insert((orig, kind), decision);
            }
            0 => {
                self.permissions.remove(&(orig, kind));
            }
            _ => return false,
        }
        self.save_permissions();
        true
    }

    pub fn clear_permissions(&mut self) {
        self.permissions.clear();
        let _ = atomic_write(&self.root.join("permissions.tsv"), "");
    }

    fn load_window_rects_file(path: &Path) -> (HashMap<String, WindowRect>, bool) {
        let (Some(txt), rec) = read_text_with_recovery(path) else {
            return (HashMap::new(), false);
        };
        let mut map = HashMap::new();
        for line in txt.lines() {
            let parts: Vec<&str> = line.splitn(5, '\t').collect();
            if parts.len() == 5 {
                let key = unesc_field(parts[0]);
                if key.is_empty() {
                    continue;
                }
                if let (Ok(left), Ok(top), Ok(right), Ok(bottom)) = (
                    parts[1].trim().parse::<i32>(),
                    parts[2].trim().parse::<i32>(),
                    parts[3].trim().parse::<i32>(),
                    parts[4].trim().parse::<i32>(),
                ) {
                    let rect = WindowRect {
                        left,
                        top,
                        right,
                        bottom,
                    };
                    if is_valid_window_rect(rect) {
                        map.insert(key, rect);
                    }
                }
            }
        }
        (map, rec)
    }

    fn save_window_rects(&self) {
        let mut keys: Vec<&String> = self.window_rects.keys().collect();
        keys.sort();
        let mut buf = String::new();
        for k in keys.into_iter().take(MAX_WINDOW_RECTS) {
            if let Some(r) = self.window_rects.get(k) {
                buf.push_str(&format!(
                    "{}\t{}\t{}\t{}\t{}\n",
                    esc_field(k),
                    r.left,
                    r.top,
                    r.right,
                    r.bottom
                ));
            }
        }
        let _ = atomic_write(&self.root.join("window_rects.tsv"), &buf);
    }

    pub fn get_window_rect(&self, topology_key: &str) -> Option<WindowRect> {
        self.window_rects.get(topology_key).copied()
    }

    pub fn set_window_rect(&mut self, topology_key: &str, rect: WindowRect) -> bool {
        let key = topology_key.trim();
        if key.is_empty() || !is_valid_window_rect(rect) {
            return false;
        }
        if !self.window_rects.contains_key(key) && self.window_rects.len() >= MAX_WINDOW_RECTS {
            if let Some(oldest_key) = self.window_rects.keys().next().cloned() {
                self.window_rects.remove(&oldest_key);
            }
        }
        self.window_rects.insert(key.to_owned(), rect);
        self.save_window_rects();
        true
    }

    pub fn clear_force_dark(&mut self) {
        self.force_dark_origins.clear();
        self.save_force_dark();
    }

    pub fn clear_zooms(&mut self) {
        self.zoom_by_origin.clear();
        let _ = atomic_write(&self.root.join("zoom.tsv"), "");
    }

    fn save_force_dark(&self) {
        self.save_host_set("force_dark.tsv", &self.force_dark_origins);
    }

    fn load_settings_file(path: &Path) -> (ShellSettings, bool) {
        let mut settings = ShellSettings::default();
        let (Some(txt), rec) = read_text_with_recovery(path) else {
            return (settings, false);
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
                    "cookie_auto_reject" => {
                        if let Some(b) = parse_setting_bool(&val) {
                            settings.cookie_auto_reject = b;
                        }
                    }
                    "fingerprint_guard" => {
                        if let Some(b) = parse_setting_bool(&val) {
                            settings.fingerprint_guard = b;
                        }
                    }
                    "theme" => {
                        settings.theme = normalize_theme_name(&val).to_owned();
                    }
                    "rtl_ui" => {
                        if let Some(b) = parse_setting_bool(&val) {
                            settings.rtl_ui = b;
                        }
                    }
                    "ui_density" => {
                        settings.ui_density = normalize_ui_density(&val).to_owned();
                    }
                    "compositor" => {
                        settings.compositor = normalize_compositor(&val).to_owned();
                    }
                    _ => {}
                }
            }
        }
        (settings, rec)
    }

    pub fn save_settings(&self) {
        let buf = format!(
            "search_engine\t{}\nhomepage\t{}\nauto_sleep_minutes\t{}\ncookie_auto_reject\t{}\nfingerprint_guard\t{}\ntheme\t{}\nrtl_ui\t{}\nui_density\t{}\ncompositor\t{}\n",
            esc_field(&self.settings.search_engine),
            esc_field(&self.settings.homepage),
            self.settings.auto_sleep_minutes,
            u8::from(self.settings.cookie_auto_reject),
            u8::from(self.settings.fingerprint_guard),
            normalize_theme_name(&self.settings.theme),
            u8::from(self.settings.rtl_ui),
            normalize_ui_density(&self.settings.ui_density),
            normalize_compositor(&self.settings.compositor),
        );
        let _ = atomic_write(&self.root.join("settings.tsv"), &buf);
    }

    fn load_zoom_file(path: &Path) -> (HashMap<String, f64>, bool) {
        let (Some(txt), rec) = read_text_with_recovery(path) else {
            return (HashMap::new(), false);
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
        (map, rec)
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
        let (Some(txt), _) = read_text_with_recovery(&self.root.join("session.tsv")) else {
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

    #[test]
    fn extract_host_handles_ipv6_ports_and_userinfo() {
        assert_eq!(extract_host("https://GitHub.com:443/a"), Some("github.com".to_owned()));
        assert_eq!(extract_host("http://127.0.0.1:8080/api"), Some("127.0.0.1".to_owned()));
        assert_eq!(extract_host("http://[::1]:3000/test"), Some("[::1]".to_owned()));
        assert_eq!(extract_host("https://user:pass@Example.ORG/x"), Some("example.org".to_owned()));
        assert_eq!(extract_host("javascript:alert(1)"), None);
    }

    #[test]
    fn never_sleep_defaults_and_custom_persistence() {
        let dir = std::env::temp_dir().join(format!("xeno_rs_store_v81_ns_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        let mut s = ShellStore::load(dir.clone());
        assert!(s.is_never_sleep("http://localhost:5173/"));
        assert!(s.is_never_sleep("http://127.0.0.1:8000/"));
        assert!(s.is_never_sleep("http://[::1]:3000/"));
        assert!(s.is_never_sleep("https://meet.google.com/abc-def"));
        assert!(s.is_never_sleep("https://ptb.discord.com/channels"));
        assert!(!s.is_never_sleep("https://example.com/"));

        assert!(s.add_never_sleep("https://internal.corp:8443/app"));
        assert!(s.is_never_sleep("https://sub.internal.corp/page"));
        let mut s2 = ShellStore::load(dir.clone());
        assert!(s2.is_never_sleep("https://internal.corp/"));
        assert!(s2.remove_never_sleep("internal.corp"));
        assert!(!ShellStore::load(dir.clone()).is_never_sleep("https://internal.corp/"));
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn adblock_allowlist_persists_and_matches_subdomains() {
        let dir = std::env::temp_dir().join(format!("xeno_rs_store_v81_ab_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        let mut s = ShellStore::load(dir.clone());
        assert!(!s.is_adblock_paused("https://news.example.com/"));
        assert!(s.toggle_adblock_paused("https://example.com/article"));
        assert!(s.is_adblock_paused("https://news.example.com/"));

        let mut s2 = ShellStore::load(dir.clone());
        assert!(s2.is_adblock_paused("https://example.com/"));
        assert!(!s2.toggle_adblock_paused("https://example.com/"));
        assert!(!ShellStore::load(dir.clone()).is_adblock_paused("https://example.com/"));
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn reading_list_roundtrip_and_done_toggle() {
        let dir = std::env::temp_dir().join(format!("xeno_rs_store_v81_rl_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        let mut s = ShellStore::load(dir.clone());
        assert!(s.add_reading_item("Rust Book", "https://doc.rust-lang.org/book/"));
        assert!(!s.add_reading_item("Dup", "https://doc.rust-lang.org/book/"));
        assert!(!s.add_reading_item("Bad", "javascript:alert(1)"));
        assert_eq!(s.toggle_reading_done(0), Some(true));

        let mut s2 = ShellStore::load(dir.clone());
        assert_eq!(s2.reading_list.len(), 1);
        assert!(s2.reading_list[0].read);
        assert_eq!(s2.reading_list[0].title, "Rust Book");
        assert!(s2.remove_reading_item(0).is_some());
        assert!(ShellStore::load(dir.clone()).reading_list.is_empty());
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn named_session_snapshots_persist_and_delete() {
        let dir = std::env::temp_dir().join(format!("xeno_rs_store_v81_sn_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        let mut s = ShellStore::load(dir.clone());
        let tabs = vec![
            SessionTab {
                ws_id: "dev".to_owned(),
                pinned: true,
                active: true,
                title: "Repo".to_owned(),
                url: "https://github.com/bahira/xeno-browser".to_owned(),
            },
            SessionTab {
                ws_id: "perso".to_owned(),
                pinned: false,
                active: false,
                title: "NTP".to_owned(),
                url: "xeno://newtab".to_owned(),
            },
        ];
        assert!(s.save_snapshot("Deep Work", &tabs));
        let mut s2 = ShellStore::load(dir.clone());
        assert_eq!(s2.snapshots.len(), 1);
        assert_eq!(s2.snapshots[0].name, "Deep Work");
        assert_eq!(s2.snapshots[0].tabs.len(), 2);
        assert!(s2.delete_snapshot(0));
        assert!(ShellStore::load(dir.clone()).snapshots.is_empty());
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn domain_notes_persist_and_clear_when_empty() {
        let dir = std::env::temp_dir().join(format!("xeno_rs_store_v81_dn_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        let mut s = ShellStore::load(dir.clone());
        assert!(s.set_domain_note("https://github.com/a/b", "Line 1\nLine 2\tOK"));
        let mut s2 = ShellStore::load(dir.clone());
        assert_eq!(s2.get_domain_note("https://github.com/other"), "Line 1\nLine 2\tOK");
        assert!(s2.set_domain_note("https://github.com/", "   "));
        assert_eq!(ShellStore::load(dir.clone()).get_domain_note("https://github.com/"), "");
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn bak_recovery_restores_corrupt_primary_file() {
        let dir = std::env::temp_dir().join(format!("xeno_rs_store_v81_bak_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        let mut s = ShellStore::load(dir.clone());
        s.settings.homepage = "https://one.example/".to_owned();
        s.save_settings();
        s.settings.homepage = "https://two.example/".to_owned();
        s.save_settings();
        let (prim, baks) = s.bak_health();
        assert!(prim >= 1 && baks >= 1);

        // Corrupt primary settings.tsv with invalid UTF-8 + NUL bytes.
        let _ = fs::write(dir.join("settings.tsv"), b"\x00\xff\xfeCORRUPT");
        let s2 = ShellStore::load(dir.clone());
        assert!(s2.recovered_files >= 1);
        assert_eq!(s2.settings.homepage, "https://one.example/");
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn history_tracks_visit_count_and_reads_legacy_3_col_tsv() {
        let dir = std::env::temp_dir().join(format!("xeno_rs_store_v81_hv_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        let _ = fs::create_dir_all(&dir);
        let _ = fs::write(
            dir.join("history.tsv"),
            "1000\tLegacy\thttps://legacy.example/\n",
        );
        let mut s = ShellStore::load(dir.clone());
        assert_eq!(s.history.len(), 1);
        assert_eq!(s.history[0].visits, 1);
        s.record_visit("Legacy", "https://legacy.example/");
        s.record_visit("Legacy", "https://legacy.example/");
        let s2 = ShellStore::load(dir.clone());
        assert_eq!(s2.history[0].visits, 3);
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn permissions_persist_and_clear_with_bak() {
        let dir = std::env::temp_dir().join(format!("xeno_rs_store_v82_perm_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        let mut s = ShellStore::load(dir.clone());
        assert_eq!(s.get_permission("https://example.com/a", 1), None);
        assert!(!s.set_permission("javascript:alert(1)", 1, 1));
        assert!(!s.set_permission("https://example.com/", 0, 1));
        assert!(s.set_permission("https://Example.COM/page", 1, 1));
        assert!(s.set_permission("https://example.com/page", 2, 2));

        // Second save creates .bak
        let s_reload = ShellStore::load(dir.clone());
        assert_eq!(s_reload.get_permission("https://example.com/other", 1), Some(1));
        assert_eq!(s_reload.get_permission("https://example.com/other", 2), Some(2));
        assert!(dir.join("permissions.tsv.bak").is_file());

        // Corrupt primary and verify recovery from .bak
        let _ = fs::write(dir.join("permissions.tsv"), b"\x00\xffBROKEN");
        let mut s_rec = ShellStore::load(dir.clone());
        assert!(s_rec.recovered_files >= 1);
        assert_eq!(s_rec.get_permission("https://example.com/", 1), Some(1));

        s_rec.clear_permissions();
        assert_eq!(ShellStore::load(dir.clone()).get_permission("https://example.com/", 1), None);
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn clear_zooms_force_dark_and_notes() {
        let dir = std::env::temp_dir().join(format!("xeno_rs_store_v82_clr_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        let mut s = ShellStore::load(dir.clone());
        s.set_zoom("https://example.com/", 1.5);
        s.toggle_force_dark("https://example.com/", true);
        s.set_domain_note("https://example.com/", "hello");
        s.clear_zooms();
        s.clear_force_dark();
        s.clear_domain_notes();

        let s2 = ShellStore::load(dir.clone());
        assert!((s2.get_zoom("https://example.com/") - 1.0).abs() < 0.001);
        assert!(!s2.is_force_dark("https://example.com/"));
        assert_eq!(s2.get_domain_note("https://example.com/"), "");
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn permission_kind_labels_cover_known_and_unknown() {
        assert_eq!(permission_kind_label(1), "Microphone");
        assert_eq!(permission_kind_label(2), "Camera");
        assert_eq!(permission_kind_label(3), "Geolocation");
        assert_eq!(permission_kind_label(4), "Notifications");
        assert_eq!(permission_kind_label(15), "Loopback Network");
        assert_eq!(permission_kind_label(999), "Unknown Permission");
    }

    #[test]
    fn settings_privacy_toggles_default_and_backwards_compat() {
        let dir = std::env::temp_dir().join(format!("xeno_rs_store_v9_legacy_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        fs::write(
            dir.join("settings.tsv"),
            "search_engine\thttps://duckduckgo.com/?q={q}\nhomepage\thttps://example.com\nauto_sleep_minutes\t20\n",
        )
        .unwrap();
        let s = ShellStore::load(dir.clone());
        assert!(s.settings.cookie_auto_reject);
        assert!(!s.settings.fingerprint_guard);
        assert_eq!(s.settings.auto_sleep_minutes, 20);
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn settings_privacy_toggles_roundtrip_and_reject_garbage_bools() {
        let dir = std::env::temp_dir().join(format!("xeno_rs_store_v9_priv_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        let mut s = ShellStore::load(dir.clone());
        assert!(s.settings.cookie_auto_reject);
        assert!(!s.settings.fingerprint_guard);
        s.settings.cookie_auto_reject = false;
        s.settings.fingerprint_guard = true;
        s.save_settings();

        let s2 = ShellStore::load(dir.clone());
        assert!(!s2.settings.cookie_auto_reject);
        assert!(s2.settings.fingerprint_guard);

        fs::write(
            dir.join("settings.tsv"),
            "cookie_auto_reject\tmaybe\nfingerprint_guard\tinvalid\n",
        )
        .unwrap();
        let s3 = ShellStore::load(dir.clone());
        assert!(s3.settings.cookie_auto_reject);
        assert!(!s3.settings.fingerprint_guard);
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn settings_v11_defaults_and_legacy_compat() {
        let dir = std::env::temp_dir().join(format!("xeno_rs_store_v11_def_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        fs::write(dir.join("settings.tsv"), "auto_sleep_minutes\t9\n").unwrap();
        let s = ShellStore::load(dir.clone());
        assert_eq!(s.settings.theme, "obsidian");
        assert!(!s.settings.rtl_ui);
        assert_eq!(s.settings.ui_density, "normal");
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn settings_v11_roundtrip_theme_rtl_and_density() {
        let dir = std::env::temp_dir().join(format!("xeno_rs_store_v11_rt_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        let mut s = ShellStore::load(dir.clone());
        s.settings.theme = "amoled".to_owned();
        s.settings.rtl_ui = true;
        s.settings.ui_density = "touch".to_owned();
        s.save_settings();
        let s2 = ShellStore::load(dir.clone());
        assert_eq!(s2.settings.theme, "amoled");
        assert!(s2.settings.rtl_ui);
        assert_eq!(s2.settings.ui_density, "touch");
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn settings_v11_normalizes_invalid_theme_density_and_rtl() {
        let dir = std::env::temp_dir().join(format!("xeno_rs_store_v11_inv_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        fs::write(
            dir.join("settings.tsv"),
            "theme\tneon\nrtl_ui\tmaybe\nui_density\tgiant\n",
        )
        .unwrap();
        let s = ShellStore::load(dir.clone());
        assert_eq!(s.settings.theme, "obsidian");
        assert!(!s.settings.rtl_ui);
        assert_eq!(s.settings.ui_density, "normal");
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn normalize_theme_and_density_helpers() {
        assert_eq!(normalize_theme_name("AMOLED"), "amoled");
        assert_eq!(normalize_theme_name("high-contrast"), "high_contrast");
        assert_eq!(normalize_theme_name("hc"), "high_contrast");
        assert_eq!(normalize_theme_name("system"), "system");
        assert_eq!(normalize_theme_name("ACCENT"), "system");
        assert_eq!(normalize_theme_name("unknown"), "obsidian");
        assert_eq!(normalize_ui_density("COMPACT"), "compact");
        assert_eq!(normalize_ui_density("touch"), "touch");
        assert_eq!(normalize_ui_density("wide"), "normal");
    }

    #[test]
    fn settings_v12_compositor_defaults_roundtrips_and_normalizes() {
        let dir = std::env::temp_dir().join(format!("xeno_rs_store_v12_comp_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        let mut s = ShellStore::load(dir.clone());
        assert_eq!(s.settings.compositor, "auto");
        s.settings.compositor = "d2d".to_owned();
        s.save_settings();
        assert_eq!(ShellStore::load(dir.clone()).settings.compositor, "d2d");
        s.settings.compositor = "gdi".to_owned();
        s.save_settings();
        assert_eq!(ShellStore::load(dir.clone()).settings.compositor, "gdi");

        let _ = fs::write(dir.join("settings.tsv"), "compositor\tvulkan_bogus\n");
        assert_eq!(ShellStore::load(dir.clone()).settings.compositor, "auto");
        assert_eq!(normalize_compositor("Direct2D"), "d2d");
        assert_eq!(normalize_compositor("GDI"), "gdi");
        assert_eq!(normalize_compositor("other"), "auto");
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn topology_hash_is_deterministic_order_independent_and_distinct() {
        let a = [(0, 0, 1920, 1080), (1920, 0, 3840, 1080)];
        let b = [(1920, 0, 3840, 1080), (0, 0, 1920, 1080)];
        let c = [(0, 0, 2560, 1440)];
        assert_eq!(compute_topology_hash(&a), compute_topology_hash(&b));
        assert_ne!(compute_topology_hash(&a), compute_topology_hash(&c));
        assert_eq!(format_topology_key(&a).len(), 16);
    }

    #[test]
    fn window_rect_validation_and_clamping() {
        let mons = [(0, 0, 1920, 1080)];
        let good = WindowRect { left: 100, top: 80, right: 1200, bottom: 800 };
        assert!(is_valid_window_rect(good));
        assert_eq!(clamp_rect_to_monitors(good, &mons), good);

        let offscreen = WindowRect { left: 3000, top: 200, right: 4200, bottom: 900 };
        let clamped = clamp_rect_to_monitors(offscreen, &mons);
        assert!(clamped.left >= 0 && clamped.right <= 1920);
        assert!(clamped.top >= 0 && clamped.bottom <= 1080);
        assert_eq!(clamped.width(), 1200);
        assert_eq!(clamped.height(), 700);

        let minimized = WindowRect { left: -32000, top: -32000, right: -31000, bottom: -31200 };
        assert!(!is_valid_window_rect(minimized));
    }

    #[test]
    fn window_rects_roundtrip_and_recover_from_bak() {
        let dir = std::env::temp_dir().join(format!("xeno_rs_store_v12_wr_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        let key1 = format_topology_key(&[(0, 0, 1920, 1080)]);
        let r1 = WindowRect { left: 120, top: 90, right: 1400, bottom: 910 };
        let r2 = WindowRect { left: 200, top: 100, right: 1500, bottom: 900 };

        let mut s = ShellStore::load(dir.clone());
        assert!(!s.set_window_rect("", r1));
        assert!(s.set_window_rect(&key1, r1));
        assert!(s.set_window_rect(&key1, r2));

        let s2 = ShellStore::load(dir.clone());
        assert_eq!(s2.get_window_rect(&key1), Some(r2));
        let (prim, baks) = s2.bak_health();
        assert!(prim >= 1 && baks >= 1);

        let _ = fs::write(dir.join("window_rects.tsv"), b"\x00\xffCORRUPT");
        let s3 = ShellStore::load(dir.clone());
        assert!(s3.recovered_files >= 1);
        assert_eq!(s3.get_window_rect(&key1), Some(r1));
        let _ = fs::remove_dir_all(&dir);
    }
}
