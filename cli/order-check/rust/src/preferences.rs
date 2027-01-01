//! Independent terminal settings. Keep the three copies identical (tools/check_settings.py).
use crossterm::{
    cursor,
    event::{self, Event, KeyCode, KeyEventKind, KeyModifiers},
    execute, terminal,
};
use serde::{
    de::{self, MapAccess, Visitor},
    Deserialize,
};
use serde_json::{json, Value};
use std::{
    collections::BTreeMap,
    env,
    fs::{self, File, OpenOptions},
    io::{self, IsTerminal, Read, Write},
    path::{Path, PathBuf},
    time::{SystemTime, UNIX_EPOCH},
};
use unicode_width::{UnicodeWidthChar, UnicodeWidthStr};

const HELP: &str = "config          방향키로 설정을 바꾸고 S로 변경 내용을 확인합니다.
config show     현재 설정을 읽습니다. --json을 붙이면 프로그램에서 읽을 수 있습니다.
--no-config     명령 앞에 붙이면 저장한 기본값을 한 번만 건너뜁니다.
CLI에서 직접 지정한 옵션을 우선합니다. Esc는 저장하지 않고 돌아갑니다.";

pub type Result<T> = std::result::Result<T, &'static str>;
type Values = BTreeMap<String, String>;
type Action = fn(&Screen, &str, &str) -> Result<String>;
const IO: &str = "settings_io";
const BAD: &str = "invalid_settings";
const LIMIT: u64 = 16_384;

#[derive(Deserialize)]
struct Schema {
    tool: String,
    storage_id: Option<String>,
    title: String,
    tabs: Vec<Tab>,
}
impl Schema {
    // 명령 이름이 바뀌어도 기존 프로필의 파일 이름과 내부 식별자는 유지한다.
    fn storage_id(&self) -> &str {
        self.storage_id.as_deref().unwrap_or(&self.tool)
    }
}
#[derive(Deserialize)]
struct Tab {
    label: String,
    rows: Vec<Row>,
}
#[derive(Deserialize)]
struct Row {
    id: String,
    label: String,
    hint: String,
    #[serde(default)]
    choices: Vec<(String, String)>,
    #[serde(default)]
    commands: Vec<String>,
    #[serde(default)]
    option: String,
    #[serde(default)]
    mode: String,
}
impl Row {
    fn name(&self, value: &str) -> &str {
        &self.choices.iter().find(|(v, _)| v == value).unwrap().1
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Record {
    version: u8,
    tool: String,
    #[serde(deserialize_with = "unique")]
    values: Values,
}
fn unique<'de, D: de::Deserializer<'de>>(deserializer: D) -> std::result::Result<Values, D::Error> {
    struct Fields;
    impl<'de> Visitor<'de> for Fields {
        type Value = Values;
        fn expecting(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
            f.write_str("settings")
        }
        fn visit_map<M: MapAccess<'de>>(self, mut map: M) -> std::result::Result<Values, M::Error> {
            let mut out = Values::new();
            while let Some((k, v)) = map.next_entry::<String, String>()? {
                if out.insert(k, v).is_some() {
                    return Err(de::Error::custom(BAD));
                }
            }
            Ok(out)
        }
    }
    deserializer.deserialize_map(Fields)
}

fn regular(path: &Path) -> Result<bool> {
    match fs::symlink_metadata(path) {
        Ok(m) => {
            #[cfg(unix)]
            {
                use std::os::unix::fs::MetadataExt;
                if m.nlink() != 1 {
                    return Err("unsafe_settings");
                }
            }
            #[cfg(windows)]
            {
                use std::os::windows::fs::MetadataExt;
                if m.file_attributes() & 1024 != 0 {
                    return Err("unsafe_settings");
                }
            }
            if m.is_file() {
                Ok(true)
            } else {
                Err("unsafe_settings")
            }
        }
        Err(e) if e.kind() == io::ErrorKind::NotFound => Ok(false),
        _ => Err(IO),
    }
}
struct Store<'a> {
    schema: Schema,
    path: PathBuf,
    profile: Option<&'a str>,
}
impl<'a> Store<'a> {
    fn new(profile: Option<&'a str>) -> Result<Self> {
        let schema: Schema =
            serde_json::from_str(include_str!("../../config.schema.json")).map_err(|_| BAD)?;
        // @rule 호출자가 검증한 프로필로 파일을 나눈다. 설정으로 계좌를 전환할 수 없다.
        let filename = match profile {
            Some(p) => format!("{}.{p}.json", schema.storage_id()),
            None => format!("{}.json", schema.storage_id()),
        };
        let home = env::home_dir().filter(|p| p.is_absolute()).ok_or(IO)?;
        Ok(Self {
            schema,
            path: home.join(".hana-cli").join(filename),
            profile,
        })
    }
    fn fields(&self) -> impl Iterator<Item = &Row> {
        self.schema
            .tabs
            .iter()
            .flat_map(|t| &t.rows)
            .filter(|r| !r.choices.is_empty())
    }
    fn defaults(&self) -> Values {
        self.fields()
            .map(|r| (r.id.clone(), r.choices[0].0.clone()))
            .collect()
    }
    fn load(&self) -> Result<Option<Values>> {
        match fs::symlink_metadata(self.path.parent().ok_or(IO)?) {
            Ok(info) => {
                if !info.is_dir() {
                    return Err("unsafe_settings");
                }
                #[cfg(windows)]
                {
                    use std::os::windows::fs::MetadataExt;
                    if info.file_attributes() & 1024 != 0 {
                        return Err("unsafe_settings");
                    }
                }
            }
            Err(e) if e.kind() == io::ErrorKind::NotFound => return Ok(None),
            Err(_) => return Err(IO),
        }
        if !regular(&self.path)? {
            return Ok(None);
        }
        let mut raw = Vec::new();
        File::open(&self.path)
            .map_err(|_| IO)?
            .take(LIMIT + 1)
            .read_to_end(&mut raw)
            .map_err(|_| IO)?;
        if raw.len() > LIMIT as usize {
            return Err(BAD);
        }
        let rec: Record = serde_json::from_slice(&raw).map_err(|_| BAD)?;
        if rec.version != 1
            || rec.tool != self.schema.storage_id()
            || rec.values.len() != self.fields().count()
        {
            return Err(BAD);
        }
        for row in self.fields() {
            if !row
                .choices
                .iter()
                .any(|(v, _)| Some(v) == rec.values.get(&row.id))
            {
                return Err(BAD);
            }
        }
        Ok(Some(rec.values))
    }
    fn document(&self, values: &Values) -> Value {
        json!({"version":1,"tool":self.schema.storage_id(),"values":values})
    }
    fn save(&self, base: Option<&Values>, values: &Values) -> Result<()> {
        // @rule 잠금 뒤 이전 설정을 다시 비교하고 같은 폴더에서 원자적으로 교체한다.
        let dir = self.path.parent().ok_or(IO)?;
        let mut builder = fs::DirBuilder::new();
        #[cfg(unix)]
        {
            use std::os::unix::fs::DirBuilderExt;
            builder.mode(0o700);
        }
        builder.recursive(true).create(dir).map_err(|_| IO)?;
        let info = fs::symlink_metadata(dir).map_err(|_| IO)?;
        if !info.is_dir() {
            return Err("unsafe_settings");
        }
        #[cfg(windows)]
        {
            use std::os::windows::fs::MetadataExt;
            if info.file_attributes() & 1024 != 0 {
                return Err("unsafe_settings");
            }
        }
        let guard = self.path.with_extension("lock");
        regular(&guard)?;
        let lock = OpenOptions::new()
            .read(true)
            .write(true)
            .create(true)
            .truncate(false)
            .open(guard)
            .map_err(|_| IO)?;
        lock.try_lock().map_err(|_| "settings_busy")?;
        if self.load()?.as_ref() != base {
            return Err("settings_changed");
        }
        let stamp = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map_err(|_| IO)?
            .as_nanos();
        let tmp = dir.join(format!(".write-{}-{stamp}", std::process::id()));
        let mut opts = OpenOptions::new();
        opts.write(true).create_new(true);
        #[cfg(unix)]
        {
            use std::os::unix::fs::OpenOptionsExt;
            opts.mode(0o600);
        }
        let mut file = opts.open(&tmp).map_err(|_| IO)?;
        let done = (|| -> io::Result<()> {
            writeln!(file, "{:#}", self.document(values))?;
            file.sync_all()?;
            drop(file);
            fs::rename(&tmp, &self.path)
        })();
        if done.is_err() {
            let _ = fs::remove_file(&tmp);
            return Err(IO);
        }
        Ok(())
    }
    fn show(&self, source: Option<&Values>, as_json: bool) -> Result<()> {
        let mut out = io::stdout().lock();
        let defaults = self.defaults();
        let values = source.unwrap_or(&defaults);
        if as_json {
            let mut data = self.document(values);
            data["tool"] = json!(self.schema.tool);
            data["saved"] = Value::Bool(source.is_some());
            if let Some(p) = self.profile {
                data["profile"] = json!(p)
            }
            writeln!(out, "{data}").map_err(|_| IO)?;
        } else {
            writeln!(out, "{}  ~/.hana-cli/{}", self.schema.tool, self.filename())
                .map_err(|_| IO)?;
            for r in self.fields() {
                writeln!(out, "  {}  {}", r.label, r.name(&values[&r.id])).map_err(|_| IO)?;
            }
        }
        Ok(())
    }
    fn filename(&self) -> &str {
        self.path.file_name().unwrap().to_str().unwrap()
    }
    fn apply(&self, args: &mut Vec<String>, values: &Values) {
        // @edge 요청 경로, 주문 허용과 인증 정보는 일반 설정에 포함하지 않는다.
        if args[0] == "stream" && args.iter().any(|a| a == "--list") {
            return;
        }
        for row in self.fields() {
            let value = &values[&row.id];
            if !row.commands.contains(&args[0])
                || args.contains(&row.option)
                || value == &row.choices[0].0
            {
                continue;
            }
            if row.id == "jobs" && !args.windows(2).any(|p| p == ["--mode", "async"]) {
                continue;
            }
            args.push(row.option.clone());
            if row.mode != "flag" {
                args.push(value.clone())
            }
        }
    }
}

fn fit(text: &str, width: usize) -> String {
    if text.width() <= width {
        return text.into();
    }
    let mut out = String::new();
    let mut used = 0;
    for ch in text.chars() {
        used += ch.width().unwrap_or(0);
        if used >= width {
            break;
        }
        out.push(ch)
    }
    out.push('…');
    out
}
fn wrap(mut text: &str, width: usize) -> Vec<String> {
    let mut lines = Vec::new();
    while !text.is_empty() && lines.len() < 2 {
        if text.width() <= width {
            lines.push(text.into());
            break;
        }
        if !lines.is_empty() {
            lines.push(fit(text, width));
            break;
        }
        let mut end = 0;
        let mut used = 0;
        for ch in text.chars() {
            used += ch.width().unwrap_or(0);
            if used > width {
                break;
            }
            end += ch.len_utf8();
        }
        if let Some(i) = text[..end].rfind(' ') {
            if text[..i].width() > width / 2 {
                end = i
            }
        }
        lines.push(text[..end].into());
        text = text[end..].trim_start();
    }
    lines
}
fn bounds() -> (usize, usize) {
    let (mut w, mut h) = terminal::size().unwrap_or((80, 24));
    if w == 0 {
        w = 80
    }
    if h == 0 {
        h = 24
    }
    (
        (w as usize).saturating_sub(3).clamp(1, 88),
        (h as usize).saturating_sub(1).max(1),
    )
}
pub struct Screen {
    color: bool,
}
impl Drop for Screen {
    fn drop(&mut self) {
        let _ = execute!(io::stdout(), cursor::Show, terminal::LeaveAlternateScreen);
        let _ = terminal::disable_raw_mode();
    }
}
impl Screen {
    fn new() -> Result<Self> {
        if !io::stdin().is_terminal()
            || !io::stdout().is_terminal()
            || env::var("TERM").as_deref() == Ok("dumb")
        {
            return Err("terminal_required");
        }
        terminal::enable_raw_mode().map_err(|_| "terminal_unavailable")?;
        let ui = Self {
            color: env::var_os("NO_COLOR").is_none(),
        };
        execute!(io::stdout(), terminal::EnterAlternateScreen, cursor::Hide)
            .map_err(|_| "terminal_unavailable")?;
        Ok(ui)
    }
    pub fn columns(&self) -> usize {
        bounds().0
    }
    pub fn key(&self) -> Result<String> {
        loop {
            let k = match event::read().map_err(|_| "terminal_unavailable")? {
                Event::Key(k) if k.kind != KeyEventKind::Release => k,
                Event::Resize(..) => return Ok("resize".into()),
                _ => continue,
            };
            let ctrl = k.modifiers.contains(KeyModifiers::CONTROL);
            if ctrl && matches!(k.code, KeyCode::Char('c' | 'C' | 'd' | 'D')) {
                return Err("interrupted");
            }
            if k.code == KeyCode::Esc {
                return Ok("esc".into());
            }
            let (width, height) = bounds();
            if width < 31 || height < 8 {
                continue;
            }
            return Ok(match k.code {
                KeyCode::Left => "left",
                KeyCode::Right => "right",
                KeyCode::Up => "up",
                KeyCode::Down => "down",
                KeyCode::BackTab => "backtab",
                KeyCode::Tab => "tab",
                KeyCode::Enter => "enter",
                KeyCode::Backspace => "back",
                KeyCode::Home => "home",
                KeyCode::End => "end",
                KeyCode::Char(ch) if !ctrl => return Ok(ch.to_string()),
                _ => "",
            }
            .into());
        }
    }
    fn paint(&self, text: String, style: &str) -> String {
        if !self.color || style.is_empty() {
            text
        } else {
            format!("\x1b[{style}m{text}\x1b[0m")
        }
    }
    pub fn draw(
        &self,
        title: &str,
        sub: &str,
        rows: &[(String, String)],
        index: usize,
        hint: &str,
        footer: &str,
    ) -> Result<()> {
        let (w, h) = bounds();
        let mut lines = Vec::new();
        if w < 31 || h < 8 {
            lines.push(fit("창을 넓혀 주세요", w));
            lines.push(fit("Esc 취소", w));
        } else {
            let tips = if h >= 11 {
                wrap(hint, w)
            } else if hint.is_empty() {
                vec![]
            } else {
                vec![fit(hint, w)]
            };
            let help = if h >= 9 {
                wrap(footer, w)
            } else {
                vec![fit(footer, w)]
            };
            let slots = (h - 5 - tips.len() - help.len()).max(1);
            let start = index
                .saturating_sub(slots / 2)
                .min(rows.len().saturating_sub(slots));
            let bar = self.paint("─".repeat(w), "2");
            lines.push(self.paint(fit(title, w), "1;36"));
            lines.push(self.paint(fit(sub, w), "1"));
            lines.push(bar.clone());
            for (i, (key, value)) in rows.iter().enumerate().skip(start).take(slots) {
                let focus = i == index;
                let right = fit(value, (w / 2).max(w.saturating_sub(key.width() + 4)));
                let left = fit(
                    &format!("{}{key}", if focus { "› " } else { "  " }),
                    w - right.width() - 2,
                );
                let gap = " ".repeat(w - left.width() - right.width() - 1);
                lines.push(self.paint(
                    format!("{left}{gap}{right} "),
                    if focus { "1;30;46" } else { "" },
                ));
            }
            if lines.len() + 2 + tips.len() + help.len() < h {
                lines.push(String::new())
            }
            lines.push(bar);
            lines.extend(tips.into_iter().map(|s| self.paint(s, "2")));
            lines.extend(help.into_iter().map(|s| self.paint(s, "36")));
        }
        lines.truncate(h);
        let mut out = io::stdout().lock();
        write!(out, "\x1b[H\x1b[2K {}\x1b[J", lines.join("\r\n\x1b[2K "))
            .and_then(|_| out.flush())
            .map_err(|_| IO)
    }
}
fn step(index: usize, count: usize, backward: bool) -> usize {
    if backward {
        (index + count - 1) % count
    } else {
        (index + 1) % count
    }
}
fn pick(
    ui: &Screen,
    title: &str,
    row: &Row,
    current: &str,
    mut pos: usize,
) -> Result<Option<String>> {
    let options: Vec<_> = row
        .choices
        .iter()
        .map(|(v, name)| (name.clone(), if v == current { "현재" } else { "" }.into()))
        .collect();
    loop {
        ui.draw(
            title,
            &row.label,
            &options,
            pos,
            &row.hint,
            "↑↓ 이동  Enter 적용  Esc 돌아가기",
        )?;
        match ui.key()?.as_str() {
            "enter" => return Ok(Some(row.choices[pos].0.clone())),
            "esc" | "q" => return Ok(None),
            "up" | "k" => pos = step(pos, options.len(), true),
            "down" | "j" => pos = step(pos, options.len(), false),
            _ => (),
        }
    }
}

fn confirm(ui: &Screen, title: &str, store: &Store, rows: &[(String, String)]) -> Result<bool> {
    let mut index = 0;
    let path = format!("~/.hana-cli/{}", store.filename());
    loop {
        ui.draw(
            title,
            "저장 전 확인",
            rows,
            index,
            if rows[index].1.width() > ui.columns() / 2 {
                &rows[index].1
            } else {
                &path
            },
            "↑↓ 확인  Enter 저장  Esc 돌아가기",
        )?;
        match ui.key()?.as_str() {
            "enter" => return Ok(true),
            "esc" | "q" => return Ok(false),
            "up" => index = step(index, rows.len(), true),
            "down" => index = step(index, rows.len(), false),
            _ => (),
        }
    }
}
fn edit(store: &Store, source: Option<&Values>, action: Option<Action>) -> Result<bool> {
    let ui = Screen::new()?;
    let defaults = store.defaults();
    let opened = source.unwrap_or(&defaults);
    let mut values = opened.clone();
    let tabs = &store.schema.tabs;
    let (mut tab, mut selected) = (0, 0);
    let mut title = format!("{}  ·  {} 환경설정", store.schema.tool, store.schema.title);
    if let Some(profile) = store.profile {
        title += &format!("  ·  {profile}")
    }
    let mut notice = String::new();
    let footer = format!(
        "↑↓ 이동  ←→ 변경  Enter 선택{}  S 저장  R 기본값  Esc 취소",
        if tabs.len() > 1 { "  Tab 탭" } else { "" }
    );
    let compact = format!(
        "↑↓ ←→ Enter{}  S 저장  R 기본값  Esc 취소",
        if tabs.len() > 1 { "  Tab 탭" } else { "" }
    );
    loop {
        let rows = &tabs[tab].rows;
        let row = &rows[selected];
        let changes: Vec<_> = store
            .fields()
            .filter(|r| values[&r.id] != opened[&r.id])
            .collect();
        let mut sub = tabs
            .iter()
            .enumerate()
            .map(|(n, t)| {
                if n == tab {
                    format!("[{}]", t.label)
                } else {
                    t.label.clone()
                }
            })
            .collect::<Vec<_>>()
            .join("    ");
        let count = if changes.is_empty() {
            String::new()
        } else {
            format!("    변경 {}건", changes.len())
        };
        if sub.width() + count.width() > ui.columns() {
            sub = format!("[{}] {}/{}", tabs[tab].label, tab + 1, tabs.len());
        }
        sub += &count;
        let labels: Vec<_> = rows
            .iter()
            .map(|r| {
                let right = if r.choices.is_empty() {
                    "상태 확인 ›".into()
                } else {
                    let prefix = if opened[&r.id] != values[&r.id] {
                        "* "
                    } else {
                        ""
                    };
                    format!("{prefix}{}", r.name(&values[&r.id]))
                };
                (r.label.clone(), right)
            })
            .collect();
        ui.draw(
            &title,
            &sub,
            &labels,
            selected,
            if notice.is_empty() {
                &row.hint
            } else {
                &notice
            },
            if ui.columns() < 45 { &compact } else { &footer },
        )?;
        notice.clear();
        let key = ui.key()?.to_ascii_lowercase();
        match key.as_str() {
            "esc" | "q" => return Ok(false),
            "tab" | "backtab" => {
                tab = step(tab, tabs.len(), key == "backtab");
                selected = 0
            }
            "up" | "k" => selected = step(selected, rows.len(), true),
            "down" | "j" => selected = step(selected, rows.len(), false),
            "home" => selected = 0,
            "end" => selected = rows.len() - 1,
            "r" => {
                values = defaults.clone();
                notice = "일반 설정을 기본값으로 바꿨습니다. S로 확인한 뒤 저장하세요.".into()
            }
            "s" => {
                if changes.is_empty() {
                    notice = "저장할 변경 사항이 없습니다.".into();
                    continue;
                }
                let review: Vec<_> = changes
                    .iter()
                    .map(|r| {
                        (
                            r.label.clone(),
                            format!("{} → {}", r.name(&opened[&r.id]), r.name(&values[&r.id])),
                        )
                    })
                    .collect();
                if confirm(&ui, &title, store, &review)? {
                    store.save(source, &values)?;
                    return Ok(true);
                }
            }
            "left" | "right" | "h" | "l" | " " | "enter" => {
                if row.choices.is_empty() {
                    if let (Some(action), Some(profile), "enter") =
                        (action, store.profile, key.as_str())
                    {
                        notice = action(&ui, profile, &row.id)?
                    }
                    continue;
                }
                let current = values.get_mut(&row.id).ok_or(BAD)?;
                let pos = row
                    .choices
                    .iter()
                    .position(|(v, _)| v == current)
                    .ok_or(BAD)?;
                if key == "enter" {
                    if let Some(v) = pick(&ui, &title, row, current, pos)? {
                        *current = v
                    }
                } else {
                    *current = row.choices
                        [step(pos, row.choices.len(), matches!(key.as_str(), "left" | "h"))]
                    .0
                    .clone();
                }
            }
            _ => (),
        }
    }
}

pub fn prepare(
    mut args: Vec<String>,
    profile: Option<&str>,
    action: Option<Action>,
) -> Result<Option<Vec<String>>> {
    let Some(cmd) = args.first().map(String::as_str) else {
        return Ok(Some(args));
    };
    if cmd == "--no-config" {
        args.remove(0);
        return Ok(Some(args));
    }
    let config = matches!(cmd, "config" | "/config");
    if !config && args.iter().any(|s| matches!(s.as_str(), "-h" | "--help")) {
        return Ok(Some(args));
    }
    if config && args.len() == 2 && matches!(args[1].as_str(), "-h" | "--help") {
        writeln!(io::stdout(), "{HELP}").map_err(|_| IO)?;
        return Ok(None);
    }
    if !config
        && !matches!(
            cmd,
            "stream"
                | "request"
                | "search"
                | "preview"
                | "update"
                | "status"
                | "list"
                | "describe"
                | "check"
        )
    {
        return Ok(Some(args));
    }
    let store = Store::new(profile)?;
    if !config && !store.fields().any(|r| r.commands.contains(&args[0])) {
        return Ok(Some(args));
    }
    let source = store.load()?;
    if !config {
        if let Some(values) = source {
            store.apply(&mut args, &values)
        }
        return Ok(Some(args));
    }
    if args[1..] == ["show"] || args[1..] == ["show", "--json"] || args[1..] == ["--json"] {
        store.show(source.as_ref(), args.last().is_some_and(|a| a == "--json"))?
    } else if args.len() != 1 {
        return Err("usage");
    } else if edit(&store, source.as_ref(), action)? {
        writeln!(io::stdout(), "설정을 저장했습니다.").map_err(|_| IO)?
    }
    Ok(None)
}
