use super::*;
use rusqlite::OptionalExtension;

pub(super) fn ticket(tx: &Transaction) -> Result<i64> {
    Ok(tx.query_row(
        "SELECT coalesce(max(ticket),0)+1 FROM desktops",
        [],
        |row| row.get(0),
    )?)
}

pub(super) fn valid(s: &str) -> bool {
    (1..=96).contains(&s.len())
        && s.bytes()
            .all(|c| c.is_ascii_alphanumeric() || b"-_".contains(&c))
}

pub(super) fn lookup(
    tx: &Transaction,
    h: &Host,
    owner: &str,
    actor: &str,
    r: &Request,
) -> Result<Lease> {
    if !valid(&r.key) {
        return Err("key".into());
    }
    let record: Option<String> = tx
        .query_row(
            "SELECT record FROM desktops WHERE owner=? AND key=?",
            params![owner, r.key],
            |row| row.get(0),
        )
        .optional()?;
    if let Some(raw) = record {
        let l: Lease = serde_json::from_str(&raw)?;
        if l.node != h.node
            || (r.op == "acquire" && (l.profile != r.profile || l.volume != r.volume))
        {
            return Err("conflict".into());
        }
        return Ok(l);
    }
    if r.op != "acquire" {
        return Err("missing".into());
    }
    let p = h.profiles.get(&r.profile).ok_or("profile")?;
    if p.gpu
        || !matches!(p.mode.as_str(), "batch" | "desktop")
        || (p.mode == "desktop" && !cfg!(target_os = "linux"))
        || (p.mode == "batch" && p.cpu != 1)
    {
        return Err("unsupported".into());
    }
    if h.slots == 0
        || p.cpu == 0
        || p.cpu > h.cpu
        || p.floor == 0
        || p.floor > p.ram
        || p.ram > h.ram
        || p.disk == 0
        || p.disk > h.disk
        || p.disk > h.owner_disk
        || h.ttl == 0
        || (!r.volume.is_empty() && !valid(&r.volume))
        || h.ttl > 86400
        || h.grace > h.ttl
    {
        return Err("limits".into());
    }
    let count: u32 = tx.query_row(
        "SELECT count(*) FROM desktops WHERE state='queued'",
        [],
        |row| row.get(0),
    )?;
    if count >= h.queue {
        return Err("backpressure".into());
    }
    let mut lease = Lease {
        binding: space::bind(tx, h, owner, actor, p, r)?,
        owner: owner.into(),
        controller: actor.into(),
        key: r.key.clone(),
        volume: r.volume.clone(),
        profile: r.profile.clone(),
        spec: p.clone(),
        node: h.node.clone(),
        ticket: ticket(tx)?,
        allocated: false,
        name: tx.query_row("SELECT 'titan-'||lower(hex(randomblob(12)))", [], |row| {
            row.get(0)
        })?,
        seq: 0,
        state: "queued".into(),
        expires: now() + 1000 * h.ttl,
        queued: now(),
        queue_ms: 0,
        started: 0,
        exported: false,
        charge: p.floor,
    };
    if !r.volume.is_empty() {
        let old:Option<String>=tx.query_row("SELECT d.record FROM workspaces w JOIN desktops d ON d.owner=w.owner AND d.key=w.lease_key WHERE w.owner=? AND w.volume=?",
            params![owner,r.volume],|row|row.get(0)).optional()?;
        if let Some(record) = old {
            let mut previous: Lease = serde_json::from_str(&record)?;
            if previous.state != "stopped"
                || previous.spec != lease.spec
                || previous.profile != lease.profile
                || previous.node != lease.node
            {
                return Err("volume".into());
            }
            previous.state = "released".into();
            save(tx, &previous, "detach", 0)?;
            lease.name = previous.name;
            lease.allocated = previous.allocated;
            lease.seq = previous.seq;
            lease.charge = previous.charge;
        }
    }
    if !lease.allocated {
        let (held,personal):(i64,i64)=tx.query_row("SELECT coalesce(sum(json_extract(record,'$.spec.disk')),0),coalesce(sum(CASE WHEN owner=? THEN json_extract(record,'$.spec.disk') ELSE 0 END),0) FROM desktops WHERE state!='released' AND json_extract(record,'$.volume')!=''",[owner],|row|Ok((row.get(0)?,row.get(1)?)))?;
        if held + i64::from(p.disk) > i64::from(h.disk)
            || personal + i64::from(p.disk) > i64::from(h.owner_disk)
        {
            return Err("limits".into());
        }
    }
    Ok(lease)
}

pub(super) fn available(tx: &Transaction, h: &Host, l: &Lease, burst: u32) -> Result<bool> {
    let mut slots = h.slots;
    let mut ram = h.ram;
    let mut cpu = h.cpu;
    let mut disk = h.disk;
    let mut personal = h.owner_disk;
    let mut stmt = tx.prepare("SELECT record FROM desktops WHERE state!='released'")?;
    for row in stmt.query_map([], |row| row.get::<_, String>(0))? {
        let other: Lease = serde_json::from_str(&row?)?;
        if other.state == "queued" && (other.ticket < l.ticket || burst > 0) {
            return Ok(false);
        }
        if other.allocated && other.name != l.name {
            disk = disk.saturating_sub(other.spec.disk);
            if other.owner == l.owner {
                personal = personal.saturating_sub(other.spec.disk);
            }
        }
        if !matches!(other.state.as_str(), "queued" | "stopped") {
            slots = slots.saturating_sub(1);
            ram = ram.saturating_sub(other.charge);
            cpu = cpu.saturating_sub(other.spec.cpu);
        }
    }
    if burst > 0 {
        return Ok(ram >= burst);
    }
    Ok(slots > 0
        && ram >= l.charge
        && cpu >= l.spec.cpu
        && disk >= l.spec.disk
        && personal >= l.spec.disk)
}

pub(super) fn admit(tx: &Transaction, h: &Host, l: &mut Lease) -> Result<bool> {
    if h.profiles.get(&l.profile) != Some(&l.spec) {
        return Err("revision".into());
    }
    if !available(tx, h, l, 0)? {
        return Ok(false);
    }
    l.allocated = true;
    Ok(true)
}
