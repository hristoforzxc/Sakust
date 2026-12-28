//! End-to-end JSON Lines backup, restore and replay of an Inbox v1 database.
//! Use the same system SQLite as the Sakust application on each host.
mod telegram;

use rusqlite::{params, Connection, OpenFlags, TransactionBehavior};
use serde::{Deserialize, Serialize};
use std::borrow::Cow;
use std::error::Error;
use std::fs::{self, File, OpenOptions};
use std::io::{BufRead, BufReader, BufWriter, Read, Write};
use std::path::{Path, PathBuf};
use std::time::Duration;

type Result<T> = std::result::Result<T, Box<dyn Error>>;
const BLOCK: usize = 65536;
const APP_ID: i64 = 1396785737;

fn main() -> Result<()> {
    let args: Vec<_> = std::env::args_os().skip(1).collect();
    if args.len() == 1 && args[0] == "--sqlite-version" {
        let conn = Connection::open_in_memory()?;
        let version: String = conn.query_row(
            "SELECT sqlite_version() || ' ' || sqlite_source_id()",
            [],
            |row| row.get(0),
        )?;
        println!("{version}");
        return Ok(());
    }
    if args.len() != 3 {
        return Err(
            "expected DATABASE import|export|import-telegram|import-telegram-slice FILE".into(),
        );
    }
    let db = Path::new(&args[0]);
    let target = Path::new(&args[2]);
    let operation = args[1].to_str().ok_or("invalid operation")?;
    let telegram = matches!(operation, "import-telegram" | "import-telegram-slice");
    let flags = match operation {
        "export" => OpenFlags::SQLITE_OPEN_READ_ONLY,
        "import" | "import-telegram" | "import-telegram-slice" => {
            OpenFlags::SQLITE_OPEN_READ_WRITE | OpenFlags::SQLITE_OPEN_CREATE
        }
        _ => return Err("unknown operation".into()),
    };
    if db == target
        || db.as_os_str().is_empty()
        || db == Path::new(":memory:")
        || db.to_string_lossy().starts_with("file:")
        || !matches!(
            (telegram, target.extension().and_then(|s| s.to_str())),
            (false, Some("jsonl" | "ndjson")) | (true, Some("json"))
        )
    {
        return Err("invalid archive path".into());
    }
    let mut conn = Connection::open_with_flags(db, flags | OpenFlags::SQLITE_OPEN_NO_MUTEX)?;
    conn.busy_timeout(Duration::from_millis(3000))?;
    if telegram {
        conn.execute_batch("PRAGMA page_size=8192")?;
    }
    conn.execute_batch("PRAGMA foreign_keys=ON; PRAGMA cache_size = -256")?;
    if telegram {
        telegram::run(&mut conn, target, operation == "import-telegram-slice")?;
        conn.close().map_err(|(_, e)| e)?;
        return Ok(());
    }
    let n = if operation == "export" {
        backup(&mut conn, target)?
    } else {
        restore(&mut conn, target)?
    };
    conn.close().map_err(|(_, e)| e)?;
    println!("{n} records");
    Ok(())
}

fn schema(db: &Connection, create: bool) -> Result<()> {
    let id: i64 = db.query_row("PRAGMA application_id", [], |r| r.get(0))?;
    let v: i64 = db.query_row("PRAGMA user_version", [], |r| r.get(0))?;
    if (id, v) == (APP_ID, 1) {
        return Ok(());
    }
    if !create
        || (id, v) != (0, 0)
        || db.query_row("SELECT count(*) FROM sqlite_master", [], |r| {
            r.get::<_, i64>(0)
        })? != 0
    {
        return Err("not an empty database or Inbox v1".into());
    }
    db.execute_batch("
        CREATE TABLE chats(id INTEGER PRIMARY KEY,key TEXT UNIQUE NOT NULL,title TEXT NOT NULL);
        CREATE TABLE messages(
            seq INTEGER PRIMARY KEY,key TEXT UNIQUE NOT NULL,chat TEXT NOT NULL REFERENCES chats(key),
            who TEXT NOT NULL,body TEXT NOT NULL,stamp INTEGER NOT NULL,
            mine INTEGER NOT NULL CHECK(mine IN (0,1)),
            unread INTEGER NOT NULL CHECK(unread IN (0,1) AND mine + unread <= 1));
        CREATE INDEX history ON messages(chat,seq);
        CREATE INDEX unread_messages ON messages(chat,seq) WHERE unread=1;
        PRAGMA application_id=1396785737;
        PRAGMA user_version=1;")?;
    Ok(())
}

fn ensure_schema(tx: &rusqlite::Transaction<'_>) -> Result<()> {
    schema(tx, true)?;
    tx.prepare(
        "SELECT c.id,c.key,c.title,m.seq,m.key,m.chat,m.who,m.body,m.stamp,m.mine,m.unread
                FROM chats c, messages m LIMIT 0",
    )?
    .query([])?
    .next()?;
    Ok(())
}

// Borrow unescaped fields. The two row kinds share a flat envelope. Missing
// strings take the empty default, rejected below for each required field.
#[derive(Deserialize)]
struct Entry<'a> {
    #[serde(borrow)]
    kind: Cow<'a, str>,
    #[serde(borrow)]
    key: Cow<'a, str>,
    #[serde(borrow, default)]
    title: Cow<'a, str>,
    #[serde(borrow, default)]
    chat: Cow<'a, str>,
    #[serde(borrow, default)]
    who: Cow<'a, str>,
    #[serde(borrow, default)]
    text: Cow<'a, str>,
    at: Option<i64>,
    mine: Option<bool>,
    unread: Option<bool>,
}

fn key(s: &str) -> Result<&str> {
    if s.is_empty()
        || s.len() > 80
        || !s
            .bytes()
            .all(|c| c.is_ascii_alphanumeric() || c == b'_' || c == b'-')
    {
        return Err("invalid key".into());
    }
    Ok(s)
}

fn field(s: &str, limit: usize) -> Result<&str> {
    if s.len() > limit || s.contains('\0') || s.bytes().all(|c| c == 32 || (9..=13).contains(&c)) {
        return Err("invalid text".into());
    }
    Ok(s)
}

fn restore(db: &mut Connection, path: &Path) -> Result<u64> {
    let mut input = BufReader::with_capacity(BLOCK, File::open(path)?);
    let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
    ensure_schema(&tx)?;
    let mut count = 0;
    {
        let (fresh, ordered): (bool, bool) = tx.query_row(
            "SELECT NOT EXISTS (SELECT 1 FROM messages),
            NOT EXISTS (SELECT 1 FROM sqlite_master WHERE type='trigger')
            AND NOT EXISTS (SELECT 1 FROM sqlite_temp_master WHERE type='trigger')",
            [],
            |r| Ok((r.get(0)?, r.get(1)?)),
        )?;
        let fresh = fresh && ordered;
        let mut scan = if ordered && !fresh {
            Some(tx.prepare("SELECT key,chat,who,body,stamp,mine FROM messages ORDER BY seq")?)
        } else {
            None
        };
        let mut replay = scan.as_mut().map(|stmt| stmt.query([])).transpose()?;
        let mut chats = tx.prepare(
            "INSERT INTO chats(key,title) SELECT ?1,?2
            WHERE NOT EXISTS (SELECT 1 FROM chats WHERE key=?1 AND title=?2)",
        )?;
        let mut messages = tx.prepare(if fresh {
            "INSERT INTO messages(key,chat,who,body,stamp,mine,unread) VALUES (?,?,?,?,?,?,?)"
        } else {
            "INSERT INTO messages(key,chat,who,body,stamp,mine,unread)
             SELECT ?1,?2,?3,?4,?5,?6,?7 WHERE NOT EXISTS (
                SELECT 1 FROM messages WHERE key=?1 AND chat=?2 AND who=?3
                AND body=?4 AND stamp=?5 AND mine=?6)"
        })?;
        let mut line = String::new();
        loop {
            line.clear();
            if (&mut input).take(BLOCK as u64 + 3).read_line(&mut line)? == 0 {
                break;
            }
            if line.ends_with('\n') {
                line.pop();
            }
            if line.ends_with('\r') {
                line.pop();
            }
            if line.len() > BLOCK {
                return Err("record exceeds limit".into());
            }
            let e: Entry<'_> = serde_json::from_str(&line)?;
            let id = key(&e.key)?;
            match e.kind.as_ref() {
                "chat" => {
                    chats.execute(params![id, field(&e.title, 180)?])?;
                }
                "message" => {
                    let peer = key(&e.chat)?;
                    let who = field(&e.who, 180)?;
                    let body = field(&e.text, 8192)?;
                    let stamp = e.at.ok_or("missing timestamp")?;
                    let mine = e.mine.ok_or("missing mine")?;
                    let unread = e.unread.ok_or("missing unread")?;
                    if !(0..=253402300799999).contains(&stamp) || mine && unread {
                        return Err("invalid timestamp or unread flag".into());
                    }
                    if let Some(rows) = &mut replay {
                        if let Some(row) = rows.next()? {
                            if text(row, 0)? == id
                                && text(row, 1)? == peer
                                && text(row, 2)? == who
                                && text(row, 3)? == body
                                && row.get::<_, i64>(4)? == stamp
                                && row.get::<_, i64>(5)? == i64::from(mine)
                            {
                                count += 1;
                                continue;
                            }
                        }
                        // No outstanding read of messages across a write.
                        replay = None;
                    }
                    if let Err(err) =
                        messages.execute(params![id, peer, who, body, stamp, mine, unread])
                    {
                        if !fresh || tx.is_autocommit() || err.sqlite_error_code() != Some(rusqlite::ErrorCode::ConstraintViolation) ||
                            !tx.query_row("SELECT EXISTS (SELECT 1 FROM messages WHERE key=? AND chat=? AND who=? AND body=? AND stamp=? AND mine=?)",
                                params![id,peer,who,body,stamp,mine], |r| r.get::<_,bool>(0))? {
                            return Err(err.into());
                        }
                    }
                }
                _ => return Err("unexpected kind".into()),
            }
            count += 1;
        }
    }
    if count == 0 {
        return Err("empty archive".into());
    }
    tx.commit()?;
    Ok(count)
}

#[derive(Serialize)]
#[serde(tag = "kind", rename_all = "lowercase")]
enum Record<'a> {
    Chat {
        key: &'a str,
        title: &'a str,
    },
    Message {
        key: &'a str,
        chat: &'a str,
        who: &'a str,
        text: &'a str,
        at: i64,
        mine: bool,
        unread: bool,
    },
}

fn text<'a>(r: &'a rusqlite::Row<'_>, col: usize) -> Result<&'a str> {
    let s = r.get_ref(col)?.as_str()?;
    if s.contains('\0') {
        return Err("NUL in database text".into());
    }
    Ok(s)
}

struct Scratch(PathBuf);
impl Drop for Scratch {
    fn drop(&mut self) {
        let _ = fs::remove_file(&self.0);
    }
}

fn backup(db: &mut Connection, path: &Path) -> Result<u64> {
    let tx = db.transaction_with_behavior(TransactionBehavior::Deferred)?;
    schema(&tx, false)?;
    let tmp = path.with_extension(format!("tmp.{}", std::process::id()));
    let file = OpenOptions::new().write(true).create_new(true).open(&tmp)?;
    let scratch = Scratch(tmp);
    let mut out = BufWriter::with_capacity(BLOCK, file);
    let mut count = 0;
    for (chats, sql) in [
        (true, "SELECT key,title FROM chats ORDER BY id"),
        (
            false,
            "SELECT seq,key,chat,who,body,stamp,mine,unread FROM messages ORDER BY seq",
        ),
    ] {
        let mut query = tx.prepare(sql)?;
        let mut rows = query.query([])?;
        while let Some(r) = rows.next()? {
            let row = if chats {
                Record::Chat {
                    key: text(r, 0)?,
                    title: text(r, 1)?,
                }
            } else {
                Record::Message {
                    key: text(r, 1)?,
                    chat: text(r, 2)?,
                    who: text(r, 3)?,
                    text: text(r, 4)?,
                    at: r.get(5)?,
                    mine: r.get(6)?,
                    unread: r.get(7)?,
                }
            };
            serde_json::to_writer(&mut out, &row)?;
            out.write_all(b"\n")?;
            count += 1;
        }
        if chats && count == 0 {
            return Err("no chats".into());
        }
    }
    out.flush()?;
    drop(out);
    tx.commit()?;
    // Atomic create without replacing an existing destination.
    fs::hard_link(&scratch.0, path)?;
    Ok(count)
}
