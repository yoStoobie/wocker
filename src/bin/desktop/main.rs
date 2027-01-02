use rusqlite::{Connection, Transaction, params};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::{
    collections::HashMap,
    io::{BufRead, Read, Write},
    process::{Command, Stdio},
    time::{Duration, SystemTime, UNIX_EPOCH},
};

mod admission;
mod driver;
mod space;
use admission::*;
use driver::driver;

type Result<T> = std::result::Result<T, Box<dyn std::error::Error>>;

#[derive(Deserialize)]
struct Host {
    #[serde(default)]
    root: String,
    db: String,
    runtime: String,
    node: String,
    slots: u32,
    cpu: u32,
    ram: u32,
    disk: u32,
    owner_disk: u32,
    grace: u64,
    ttl: u64,
    queue: u32,
    actors: HashMap<String, String>,
    allowed: HashMap<String, Vec<String>>,
    #[serde(default)]
    expires: HashMap<String, u64>,
    profiles: HashMap<String, Profile>,
}

#[derive(Serialize, Deserialize, Clone, PartialEq)]
struct Profile {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    fixed: Option<space::Image>,
    mode: String,
    #[serde(default)]
    gpu: bool,
    cpu: u32,
    ram: u32,
    floor: u32,
    disk: u32,
}

#[derive(Deserialize, Default)]
#[serde(default, deny_unknown_fields)]
struct Request {
    space: String,
    generation: Option<i64>,
    op: String,
    key: String,
    profile: String,
    volume: String,
    target: String,
    sequence: Option<u32>,
    digest: String,
}

#[derive(Serialize, Deserialize)]
struct Lease {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    binding: Option<space::Binding>,
    owner: String,
    key: String,
    controller: String,
    profile: String,
    spec: Profile,
    volume: String,
    node: String,
    allocated: bool,
    name: String,
    ticket: i64,
    state: String,
    charge: u32,
    seq: u32,
    expires: u64,
    queued: u64,
    queue_ms: u64,
    started: u64,
    exported: bool,
}

fn now() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap()
        .as_millis() as u64
}

fn save(tx: &Transaction, l: &Lease, op: &str, elapsed: u64) -> Result<()> {
    tx.execute("INSERT INTO desktops VALUES(?,?,?,?,?) ON CONFLICT(owner,key) DO UPDATE SET ticket=excluded.ticket,state=excluded.state,record=excluded.record",
        params![l.owner,l.key,l.ticket,l.state,serde_json::to_string(l)?])?;
    if l.state == "released" && !l.allocated {
        tx.execute(
            "DELETE FROM workspaces WHERE owner=? AND lease_key=?",
            params![l.owner, l.key],
        )?;
    }
    if !l.volume.is_empty() && l.state != "released" {
        tx.execute("INSERT INTO workspaces VALUES(?,?,?,?) ON CONFLICT(owner,volume) DO UPDATE SET lease_key=excluded.lease_key WHERE resource=excluded.resource", params![l.owner,l.volume,l.name,l.key])?;
    }
    tx.execute(
        "INSERT INTO transitions(ticket,at,operation,state,elapsed) VALUES(?,?,?,?,?)",
        params![l.ticket, now() as i64, op, l.state, elapsed as i64],
    )?;
    Ok(())
}

fn run(args: &[String], request: &[u8], session: Option<&mut driver::Session>) -> Result<Value> {
    let config = args.get(1).ok_or("config")?;
    let actor = args.get(2).ok_or("actor")?;
    let host: Host = serde_json::from_slice(&std::fs::read(config)?)?;
    let owner = host.actors.get(actor).ok_or("actor")?;
    if !owner
        .split_once('/')
        .is_some_and(|(project, bot)| valid(project) && valid(bot))
    {
        return Err("actor".into());
    }
    if host.expires.get(actor).is_some_and(|until| *until <= now()) {
        return Err("expired".into());
    }
    if request.len() > 4096 {
        return Err("limits".into());
    }
    let r: Request = serde_json::from_slice(request)?;
    let mut db = Connection::open(&host.db)?;
    db.busy_timeout(Duration::from_secs(5))?;
    let tx = db.transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)?;
    let version = tx.query_row("PRAGMA user_version", [], |row| row.get::<_, i32>(0))?;
    if version == 0 {
        tx.execute_batch(include_str!("../../../migrations/desktop/0001.sql"))?;
    }
    if version < 2 {
        tx.execute_batch(include_str!("../../../migrations/desktop/0002.sql"))?;
    }
    if version > 2 {
        return Err("schema".into());
    }
    let mut l = lookup(&tx, &host, owner, actor, &r)?;
    space::authorize(&tx, &host, actor, &l, &r)?;
    let mut action = "";
    let mut next = "ready";
    let mut reply = Value::Null;
    let op = r.op.as_str();
    let persistent = !l.volume.is_empty();
    let ready = l.state == "ready";
    let expired = now() >= l.expires;
    if op != "status" && op != "expire" && actor != &l.controller {
        return Err("controller".into());
    }
    if expired
        && !matches!(
            op,
            "status" | "expire" | "export" | "release" | "stop" | "reconcile"
        )
    {
        return Err("expired".into());
    }
    match op {
        "status" => (),
        "reconcile"
            if l.state == "quarantine" && l.binding.as_ref().is_some_and(|b| b.destroying) =>
        {
            (action, next) = ("destroy", "released");
        }
        "heartbeat" if ready => {
            l.expires = now() + host.ttl * 1000;
        }
        "acquire" | "poll" => {
            if l.state == "queued" && admit(&tx, &host, &mut l)? {
                action = if l.seq == 0 { "create" } else { "resume" };
            }
        }
        "burst"
            if ready
                && l.charge < l.spec.ram
                && available(&tx, &host, &l, l.spec.ram - l.charge)? =>
        {
            action = "burst";
            l.charge = l.spec.ram;
        }
        "reclaim" if ready && l.charge > l.spec.floor => {
            action = "reclaim";
        }
        "handoff"
            if ready
                && host.actors.get(&r.target) == Some(owner)
                && host
                    .expires
                    .get(&r.target)
                    .is_none_or(|until| *until > now()) =>
        {
            l.controller = r.target.clone();
        }
        "disconnect" if ready => {
            l.state = "grace".into();
            l.expires = l.expires.min(now() + host.grace * 1000);
        }
        "connect" if l.state == "grace" || ready => {
            action = "probe";
        }
        "screen" | "input" if ready && l.spec.mode == "desktop" && r.sequence == Some(l.seq) => {
            action = op;
        }
        "run" if l.spec.mode != "batch" => return Err("unsupported".into()),
        "swap" if l.spec.mode != "desktop" => return Err("unsupported".into()),
        "swap" | "run"
            if ready
                && r.sequence == Some(l.seq)
                && host
                    .allowed
                    .get(owner)
                    .is_some_and(|items| items.contains(&r.digest))
                && r.digest.len() == 64
                && r.digest.bytes().all(|b| b.is_ascii_hexdigit()) =>
        {
            action = op;
            l.exported = false;
        }
        "export" if ready || l.state == "grace" || l.state == "released" => {
            let data: String = tx.query_row(
                "SELECT payload FROM evidence WHERE ticket=? ORDER BY sequence DESC LIMIT 1",
                [l.ticket],
                |row| row.get(0),
            )?;
            reply = serde_json::from_str(&data)?;
            l.exported = true;
        }
        "expire" | "cancel" if l.state == "queued" && (op == "cancel" || expired) => {
            l.state = if !l.allocated { "released" } else { "stopped" }.into();
        }
        "expire" if l.state == "pending" && now() > l.started + 3_600_000 => {
            l.state = "quarantine".into();
        }
        "release" | "stop" | "expire" | "cancel"
            if (ready || l.state == "grace")
                && match op {
                    "expire" => expired,
                    "stop" => persistent,
                    "release" => persistent || l.exported,
                    _ => true,
                } =>
        {
            (action, next) = if persistent {
                ("stop", "stopped")
            } else {
                ("destroy", "released")
            };
        }
        _ => return Err("state".into()),
    }
    if !action.is_empty() {
        if let Some(binding) = &mut l.binding {
            binding.destroying = action == "destroy";
        }
        l.seq = l.seq.checked_add(1).ok_or("sequence")?;
        l.state = "pending".into();
        l.started = now();
        if matches!(action, "create" | "resume") {
            l.queue_ms = l.started.saturating_sub(l.queued);
        }
        save(&tx, &l, action, 0)?;
        tx.commit()?;
        let result = driver(&host, config, &l, action, &r, session);
        let tx = db.transaction_with_behavior(rusqlite::TransactionBehavior::Immediate)?;
        let current = lookup(&tx, &host, owner, actor, &r)?;
        if current.state != "pending" || current.seq != l.seq {
            return Err("fenced".into());
        }
        match result {
            Ok(value) if value["unsupported"] == true && action == "create" => {
                l.state = "released".into();
                l.allocated = false;
                save(&tx, &l, "unsupported", now() - l.started)?;
                tx.commit()?;
                return Err("unsupported".into());
            }
            Ok(value) => {
                l.state = next.into();
                if action == "reclaim" && value["confirmedMiB"] == l.spec.floor {
                    l.charge = l.spec.floor;
                }
                if matches!(action, "create" | "resume" | "probe") {
                    l.expires = now() + host.ttl * 1000;
                }
                if matches!(action, "create" | "resume" | "swap" | "run") {
                    tx.execute(
                        "INSERT INTO evidence VALUES(?,?,?)",
                        params![l.ticket, l.seq, value.to_string()],
                    )?;
                }
                reply = value;
            }
            Err(_) => l.state = "quarantine".into(),
        }
        save(&tx, &l, action, now() - l.started)?;
        tx.commit()?;
        if l.state == "quarantine" {
            return Err("quarantine".into());
        }
    } else {
        if op != "status" {
            save(&tx, &l, op, 0)?;
        }
        tx.commit()?;
    }
    let mut response = json!({"state":l.state,"ticket":l.ticket,"expires":l.expires,"sequence":l.seq,"chargeMiB":l.charge,
        "queueMs":l.queue_ms,"reply":reply});
    if let Some(receipt) = space::receipt(&l) {
        response["receipt"] = receipt;
    }
    Ok(response)
}

fn respond(result: Result<Value>) -> bool {
    match result {
        Ok(v) => {
            println!("{v}");
            true
        }
        Err(e) => {
            let message = e.to_string();
            let code = match message.as_str() {
                "unsupported" | "controller" | "expired" | "quarantine" | "backpressure"
                | "state" | "missing" | "limits" | "profile" | "volume" | "conflict"
                | "revision" | "actor" | "fenced" => message.as_str(),
                _ => "unavailable",
            };
            println!("{}", json!({"error":code}));
            false
        }
    }
}

fn main() -> std::io::Result<()> {
    let args: Vec<_> = std::env::args().collect();
    let mut input = std::io::stdin().lock();
    let mut request = Vec::new();
    if args.get(3).is_some_and(|arg| arg == "--stream") {
        let mut session = driver::Session::default();
        loop {
            request.clear();
            if (&mut input).take(4098).read_until(b'\n', &mut request)? == 0 {
                break;
            }
            if request.pop() != Some(b'\n') || !respond(run(&args, &request, Some(&mut session))) {
                break;
            }
            std::io::stdout().flush()?;
        }
    } else {
        input.take(4097).read_to_end(&mut request)?;
        if !respond(run(&args, &request, None)) {
            std::process::exit(1);
        }
    }
    Ok(())
}
