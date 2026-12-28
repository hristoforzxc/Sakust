//! Telegram Desktop JSON comparison for the documented benchmark input subset.
//! Both readers use the same Serde visitors, validation and SQLite statements.
//! A seed passes each message directly to the current output, so even a chat
//! with millions of messages does not need a Vec of posts or a JSON DOM.
use super::{schema, text, Result, BLOCK};
use rusqlite::{params, Connection, Rows, Statement, TransactionBehavior};
use serde::de::{DeserializeSeed, Error, IgnoredAny, MapAccess, SeqAccess, Visitor};
use serde::{Deserialize, Deserializer};
use std::borrow::Cow;
use std::collections::HashMap;
use std::fmt;
use std::fs::File;
use std::io::{BufReader, Read, Seek};
use std::path::Path;

#[derive(Deserialize)]
#[serde(transparent)]
struct Str<'a>(#[serde(borrow)] Cow<'a, str>);

struct Number(i64);
impl<'de> Deserialize<'de> for Number {
    fn deserialize<D: Deserializer<'de>>(d: D) -> std::result::Result<Self, D::Error> {
        struct Integer;
        impl Visitor<'_> for Integer {
            type Value = Number;
            fn expecting(&self, f: &mut fmt::Formatter) -> fmt::Result {
                f.write_str("a decimal integer or its canonical string")
            }
            fn visit_i64<E: Error>(self, n: i64) -> std::result::Result<Number, E> {
                Ok(Number(n))
            }
            fn visit_u64<E: Error>(self, n: u64) -> std::result::Result<Number, E> {
                n.try_into().map(Number).map_err(E::custom)
            }
            fn visit_str<E: Error>(self, s: &str) -> std::result::Result<Number, E> {
                if s.starts_with('+') || s.starts_with("-0") || (s.starts_with('0') && s.len() > 1)
                {
                    return Err(E::custom("noncanonical integer"));
                }
                s.parse::<i64>().map(Number).map_err(E::custom)
            }
        }
        d.deserialize_any(Integer)
    }
}

// A plain string, or a list mixing strings with {"text": ...} fragments.
// Only the chosen representation is joined. Unescaped slices can be borrowed.
#[derive(Clone, Copy)]
struct Body {
    fragment: bool,
}
impl<'de> DeserializeSeed<'de> for Body {
    type Value = Cow<'de, str>;
    fn deserialize<D: Deserializer<'de>>(self, d: D) -> std::result::Result<Self::Value, D::Error> {
        d.deserialize_any(self)
    }
}
impl<'de> Visitor<'de> for Body {
    type Value = Cow<'de, str>;
    fn expecting(&self, f: &mut fmt::Formatter) -> fmt::Result {
        f.write_str("text or message fragments")
    }
    fn visit_borrowed_str<E: Error>(self, s: &'de str) -> std::result::Result<Self::Value, E> {
        Ok(Cow::Borrowed(s))
    }
    fn visit_str<E: Error>(self, s: &str) -> std::result::Result<Self::Value, E> {
        Ok(Cow::Owned(s.to_owned()))
    }
    fn visit_map<M: MapAccess<'de>>(
        self,
        mut map: M,
    ) -> std::result::Result<Self::Value, M::Error> {
        if !self.fragment {
            return Err(M::Error::custom("expected array or string"));
        }
        let mut part = None;
        while let Some(Str(k)) = map.next_key()? {
            if k == "text" {
                if part.is_some() {
                    return Err(M::Error::duplicate_field("text"));
                }
                part = Some(map.next_value::<Str>()?.0);
            } else {
                map.next_value::<IgnoredAny>()?;
            }
        }
        part.ok_or_else(|| M::Error::missing_field("text"))
    }
    fn visit_seq<A: SeqAccess<'de>>(
        self,
        mut seq: A,
    ) -> std::result::Result<Self::Value, A::Error> {
        if self.fragment {
            return Err(A::Error::custom("nested text fragments"));
        }
        let part = Body { fragment: true };
        let Some(first) = seq.next_element_seed(part)? else {
            return Ok(Cow::Borrowed(""));
        };
        let Some(second) = seq.next_element_seed(part)? else {
            return Ok(first);
        };
        let mut out = String::with_capacity(first.len() + second.len());
        out.push_str(&first);
        out.push_str(&second);
        while let Some(value) = seq.next_element_seed(part)? {
            out.push_str(&value);
        }
        Ok(Cow::Owned(out))
    }
}

#[derive(Deserialize, Clone, Copy)]
#[serde(field_identifier, rename_all = "snake_case")]
enum Key {
    Id,
    Type,
    DateUnixtime,
    From,
    FromId,
    Author,
    Text,
    TextEntities,
    #[serde(other)]
    Extra,
}

#[derive(Default)]
struct Message<'a> {
    id: Option<Number>,
    seconds: Option<Number>,
    kind: Cow<'a, str>,
    sender: Cow<'a, str>,
    who: Cow<'a, str>,
    author: Cow<'a, str>,
    body: Option<Cow<'a, str>>,
}
struct Post;
impl<'de> Visitor<'de> for Post {
    type Value = Message<'de>;
    fn expecting(&self, f: &mut fmt::Formatter) -> fmt::Result {
        f.write_str("a message")
    }
    fn visit_map<M: MapAccess<'de>>(
        self,
        mut map: M,
    ) -> std::result::Result<Self::Value, M::Error> {
        let mut row = Message::default();
        let mut seen = 0u16;
        while let Some(key) = map.next_key::<Key>()? {
            let bit = 1u16 << key as u16;
            if !matches!(key, Key::Extra) && seen & bit != 0 {
                return Err(M::Error::custom("duplicate message field"));
            }
            seen |= bit;
            match key {
                Key::Id => row.id = Some(map.next_value()?),
                Key::DateUnixtime => row.seconds = Some(map.next_value()?),
                Key::Type => row.kind = map.next_value::<Str>()?.0,
                Key::From | Key::FromId | Key::Author => {
                    let s = map
                        .next_value::<Option<Str>>()?
                        .map(|s| s.0)
                        .unwrap_or_default();
                    match key {
                        Key::From => row.who = s,
                        Key::Author => row.author = s,
                        _ => row.sender = s,
                    }
                }
                Key::Text => row.body = Some(map.next_value_seed(Body { fragment: false })?),
                Key::TextEntities if row.body.is_none() => {
                    row.body = Some(map.next_value_seed(Body { fragment: false })?)
                }
                _ => {
                    map.next_value::<IgnoredAny>()?;
                }
            }
        }
        Ok(row)
    }
}
impl<'de> Deserialize<'de> for Message<'de> {
    fn deserialize<D: Deserializer<'de>>(d: D) -> std::result::Result<Self, D::Error> {
        d.deserialize_map(Post)
    }
}

#[derive(Default)]
struct Report {
    chats: usize,
    messages: usize,
    skipped: usize,
    owner: String,
}

struct Scan<'a> {
    chats: Rows<'a>,
    messages: Rows<'a>,
    peer: String,
    senders: HashMap<String, i64>,
    key: String,
}

enum Output<'a> {
    Identify(&'a mut Vec<(String, String)>),
    Insert {
        peers: &'a [(String, String)],
        owner: &'a str,
        key: String,
        messages: Statement<'a>,
    },
    Stage {
        chats: Statement<'a>,
        messages: Statement<'a>,
    },
    Check(Scan<'a>),
}
struct Import<'a> {
    output: Output<'a>,
    report: Report,
}

fn empty(s: &str) -> bool {
    s.bytes().all(|c| c == 32 || (9..=13).contains(&c))
}
fn label(s: &str) -> Result<&str> {
    if s.len() > 180 || s.contains('\0') {
        return Err("invalid label".into());
    }
    Ok(s)
}

impl Import<'_> {
    fn post(&mut self, row: Message<'_>) -> Result<()> {
        match row.kind.as_ref() {
            "service" | "unsupported" => {
                self.report.skipped += 1;
                return Ok(());
            }
            "message" => (),
            _ => return Err("unexpected type".into()),
        }
        let body = row.body.ok_or("expected message text")?;
        if empty(&body) {
            self.report.skipped += 1;
            return Ok(());
        }
        if body.len() > 8192 || body.contains('\0') {
            return Err("invalid body".into());
        }
        let Number(id) = row.id.ok_or("missing message id")?;
        let Number(seconds) = row.seconds.ok_or("missing timestamp")?;
        if id == 0 || !(0..=253402300799).contains(&seconds) {
            return Err("invalid message number".into());
        }
        let stamp = seconds * 1000;
        let sender = label(&row.sender)?;
        let mut who = label(&row.who)?;
        if empty(who) {
            who = label(&row.author)?;
        }
        if empty(who) {
            who = sender;
        }
        if empty(who) {
            who = "Неизвестный отправитель";
        }
        match &mut self.output {
            Output::Identify(_) => return Err("unexpected message during catalog scan".into()),
            Output::Insert {
                peers,
                owner,
                key,
                messages,
            } => {
                use std::fmt::Write;
                let (peer, _) = peers.get(self.report.chats).ok_or("extra chat")?;
                key.clear();
                write!(key, "{peer}_{id}")?;
                let mine = !owner.is_empty() && *owner == sender;
                messages.execute(params![key.as_str(), peer, who, body.as_ref(), stamp, mine])?;
            }
            Output::Stage { messages, .. } => {
                messages.execute(params![
                    self.report.chats + 1,
                    id,
                    sender,
                    who,
                    body.as_ref(),
                    stamp
                ])?;
            }
            Output::Check(scan) => {
                use std::fmt::Write;
                let stored = scan.messages.next()?.ok_or("extra message")?;
                let peer = text(stored, 1)?;
                if scan.peer.is_empty() {
                    scan.peer.push_str(peer);
                }
                scan.key.clear();
                write!(&mut scan.key, "{peer}_{id}")?;
                if peer != scan.peer
                    || text(stored, 0)? != scan.key
                    || text(stored, 2)? != who
                    || text(stored, 3)? != body
                    || stored.get::<_, i64>(4)? != stamp
                {
                    return Err("message differs".into());
                }
                let mine = stored.get::<_, i64>(5)?;
                if let Some(&flag) = scan.senders.get(sender) {
                    if flag != mine {
                        return Err("sender differs".into());
                    }
                } else {
                    if scan.senders.len() >= 256 {
                        return Err("restart with staging".into());
                    }
                    scan.senders.insert(sender.to_owned(), mine);
                }
            }
        }
        self.report.messages += 1;
        Ok(())
    }

    fn chat(&mut self, kind: &str, id: i64, title: &str) -> Result<()> {
        if id == 0 {
            return Err("invalid peer id".into());
        }
        let prefix = match kind {
            "private_group" => "tg_chat",
            "personal_chat" | "bot_chat" => "tg_user",
            "private_channel" | "public_channel" | "private_supergroup" | "public_supergroup" => {
                "tg_channel"
            }
            _ => return Err("chat outside the comparison subset".into()),
        };
        let key = format!("{prefix}_{id}");
        let fallback;
        let name = if empty(label(title)?) {
            fallback = format!("Telegram {id}");
            &fallback
        } else {
            title
        };
        self.report.chats += 1;
        match &mut self.output {
            Output::Identify(peers) => {
                if peers.len() >= 1024 {
                    return Err("catalog limit".into());
                }
                peers.push((key, name.to_owned()));
            }
            Output::Insert { peers, .. } => {
                let (peer, heading) = peers.get(self.report.chats - 1).ok_or("extra chat")?;
                if *peer != key || heading != name {
                    return Err("chat changed".into());
                }
            }
            Output::Stage { chats, .. } => {
                chats.execute(params![self.report.chats, key, name])?;
            }
            Output::Check(scan) => {
                let stored = scan.chats.next()?.ok_or("extra chat")?;
                if (!scan.peer.is_empty() && key != scan.peer)
                    || text(stored, 0)? != key
                    || text(stored, 1)? != name
                {
                    return Err("chat differs".into());
                }
                scan.peer.clear();
            }
        }
        Ok(())
    }
}

#[derive(Clone, Copy)]
enum Group {
    Root,
    Section,
    Chats,
    Chat,
    Messages,
}
struct Seed<'a, 'b>(Group, &'a mut Import<'b>);
impl<'de> DeserializeSeed<'de> for Seed<'_, '_> {
    type Value = ();
    fn deserialize<D: Deserializer<'de>>(self, d: D) -> std::result::Result<(), D::Error> {
        match self.0 {
            Group::Chats | Group::Messages => d.deserialize_seq(self),
            _ => d.deserialize_map(self),
        }
    }
}
impl<'de> Visitor<'de> for Seed<'_, '_> {
    type Value = ();
    fn expecting(&self, f: &mut fmt::Formatter) -> fmt::Result {
        f.write_str("a Telegram Desktop export")
    }
    fn visit_seq<A: SeqAccess<'de>>(self, mut seq: A) -> std::result::Result<(), A::Error> {
        match self.0 {
            Group::Chats => while seq.next_element_seed(Seed(Group::Chat, self.1))?.is_some() {},
            Group::Messages => {
                while let Some(row) = seq.next_element::<Message>()? {
                    self.1.post(row).map_err(A::Error::custom)?;
                }
            }
            _ => return Err(A::Error::custom("unexpected array")),
        }
        Ok(())
    }
    fn visit_map<M: MapAccess<'de>>(self, mut map: M) -> std::result::Result<(), M::Error> {
        #[derive(Deserialize)]
        struct Personal {
            user_id: Number,
        }
        let mut names = std::collections::HashSet::new();
        let (mut envelope, mut list, mut messages) = (false, false, false);
        let (mut id, mut title, mut kind) = (0, Cow::Borrowed(""), Cow::Borrowed(""));
        while let Some(Str(k)) = map.next_key()? {
            if names.contains(&k) {
                return Err(M::Error::custom("duplicate member"));
            }
            match (self.0, k.as_ref()) {
                (Group::Root, "chats" | "left_chats") => {
                    map.next_value_seed(Seed(Group::Section, self.1))?;
                    envelope = true;
                }
                (Group::Root, "personal_information") => {
                    let n = map.next_value::<Personal>()?.user_id.0;
                    if n <= 0 {
                        return Err(M::Error::custom("account id"));
                    }
                    self.1.report.owner = format!("user{n}");
                    envelope = true;
                }
                (Group::Section, "list") => {
                    map.next_value_seed(Seed(Group::Chats, self.1))?;
                    list = true;
                }
                (Group::Chat | Group::Root, "messages") => {
                    if matches!(self.1.output, Output::Identify(_)) {
                        map.next_value::<IgnoredAny>()?;
                    } else {
                        map.next_value_seed(Seed(Group::Messages, self.1))?;
                    }
                    messages = true;
                }
                (Group::Chat | Group::Root, "id") => id = map.next_value::<Number>()?.0,
                (Group::Chat | Group::Root, "type") => kind = map.next_value::<Str>()?.0,
                (Group::Chat | Group::Root, "name") => {
                    title = map
                        .next_value::<Option<Str>>()?
                        .map(|v| v.0)
                        .unwrap_or_default()
                }
                _ => {
                    map.next_value::<IgnoredAny>()?;
                }
            }
            names.insert(k);
        }
        if matches!(self.0, Group::Section) {
            if !list {
                return Err(M::Error::missing_field("list"));
            }
        } else if envelope {
            if messages || self.1.report.chats == 0 {
                return Err(M::Error::custom("invalid export"));
            }
        } else if messages {
            self.1.chat(&kind, id, &title).map_err(M::Error::custom)?;
        } else {
            return Err(M::Error::missing_field("messages"));
        }
        Ok(())
    }
}

fn document<'de, R: serde_json::de::Read<'de>>(
    mut json: serde_json::Deserializer<R>,
    out: &mut Import<'_>,
) -> Result<()> {
    Seed(Group::Root, out).deserialize(&mut json)?;
    json.end()?;
    if let Output::Check(scan) = &out.output {
        let owner = &out.report.owner;
        if scan
            .senders
            .iter()
            .any(|(s, &mine)| mine != i64::from(!owner.is_empty() && s == owner))
        {
            return Err("account differs".into());
        }
    }
    Ok(())
}

fn process(source: &mut File, slice: Option<&[u8]>, output: Output<'_>) -> Result<Report> {
    let mut state = Import {
        output,
        report: Report::default(),
    };
    if let Some(bytes) = slice {
        document(serde_json::Deserializer::from_slice(bytes), &mut state)?;
    } else {
        let reader = BufReader::with_capacity(BLOCK, source);
        document(serde_json::Deserializer::from_reader(reader), &mut state)?;
    }
    Ok(state.report)
}

fn restore(db: &Connection, input: &mut File, slice: bool) -> Result<Report> {
    // The in-memory mode can reuse the same allocation on both passes.
    let mut bytes;
    let slice = if slice {
        bytes = Vec::with_capacity(usize::try_from(input.metadata()?.len())?);
        input.read_to_end(&mut bytes)?;
        Some(bytes.as_slice())
    } else {
        None
    };
    let (fresh, ordered): (bool, bool) = db.query_row(
        "SELECT NOT EXISTS (SELECT 1 FROM messages),
         NOT EXISTS (SELECT 1 FROM sqlite_master WHERE type='trigger')
         AND NOT EXISTS (SELECT 1 FROM sqlite_temp_master WHERE type='trigger')",
        [],
        |r| Ok((r.get(0)?, r.get(1)?)),
    )?;
    if ordered
        && fresh
        && db.query_row("SELECT NOT EXISTS (SELECT 1 FROM chats)", [], |r| {
            r.get::<_, bool>(0)
        })?
    {
        let mut peers = Vec::new();
        let survey = process(input, slice, Output::Identify(&mut peers));
        if slice.is_none() {
            input.rewind()?;
        }
        if let Ok(meta) = survey {
            let mut chats = db.prepare("INSERT INTO chats(key,title) VALUES (?,?)")?;
            for (key, title) in &peers {
                chats.execute(params![key, title])?;
            }
            let report = process(input, slice, Output::Insert {
                peers: &peers,
                owner: &meta.owner,
                key: String::new(),
                messages: db.prepare("INSERT INTO messages(key,chat,who,body,stamp,mine,unread) VALUES (?,?,?,?,?,?,0)")?,
            })?;
            if report.owner != meta.owner || report.chats != peers.len() {
                return Err("metadata changed".into());
            }
            return Ok(report);
        }
    }
    if ordered && !fresh {
        let mut chats = db.prepare("SELECT key,title FROM chats ORDER BY id")?;
        let mut messages =
            db.prepare("SELECT key,chat,who,body,stamp,mine FROM messages ORDER BY seq")?;
        let scan = Scan {
            chats: chats.query([])?,
            messages: messages.query([])?,
            senders: HashMap::new(),
            peer: String::new(),
            key: String::new(),
        };
        if let Ok(report) = process(input, slice, Output::Check(scan)) {
            return Ok(report);
        }
        input.rewind()?;
    }
    db.execute_batch("CREATE TEMP TABLE tg_chats(slot INTEGER PRIMARY KEY,key TEXT UNIQUE,title TEXT);
        CREATE TEMP TABLE tg_messages(slot INTEGER,msg INTEGER,sender TEXT,who TEXT,body TEXT,stamp INTEGER);")?;
    let report = process(
        input,
        slice,
        Output::Stage {
            chats: db.prepare("INSERT INTO tg_chats VALUES (?,?,?)")?,
            messages: db.prepare("INSERT INTO tg_messages VALUES (?,?,?,?,?,?)")?,
        },
    )?;
    db.execute("INSERT INTO chats(key,title) SELECT t.key,t.title FROM tg_chats t
                WHERE NOT EXISTS (SELECT 1 FROM chats c WHERE c.key=t.key AND c.title=t.title) ORDER BY t.slot",[])?;
    let filter = if ordered && fresh {
        ""
    } else {
        "WHERE NOT EXISTS (SELECT 1 FROM messages m WHERE m.key=a.key AND m.chat=a.chat AND m.who=a.who
          AND m.body=a.body AND m.stamp=a.stamp AND m.mine=a.mine)"
    };
    db.execute(
        &format!(
            "WITH incoming AS (
            SELECT t.rowid AS seq,c.key||'_'||t.msg AS key,c.key AS chat,t.who,t.body,t.stamp,
                   CASE WHEN ?1<>'' AND t.sender=?1 THEN 1 ELSE 0 END AS mine
            FROM tg_messages t JOIN tg_chats c ON c.slot=t.slot
        ) INSERT INTO messages(key,chat,who,body,stamp,mine,unread)
        SELECT a.key,a.chat,a.who,a.body,a.stamp,a.mine,0 FROM incoming a {filter} ORDER BY a.seq"
        ),
        [&report.owner],
    )?;
    Ok(report)
}

pub(super) fn run(db: &mut Connection, path: &Path, slice: bool) -> Result<()> {
    let mut input = File::open(path)?;
    let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
    schema(&tx, true)?;
    let report = restore(&tx, &mut input, slice)?;
    tx.commit()?;
    println!(
        "{} chats, {} messages, {} skipped",
        report.chats, report.messages, report.skipped
    );
    Ok(())
}
