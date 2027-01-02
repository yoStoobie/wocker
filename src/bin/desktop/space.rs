use super::*;

#[derive(Serialize, Deserialize, Clone, PartialEq)]
#[serde(deny_unknown_fields)]
pub(super) struct Image {
    os: String,
    isolation: String,
    digest: String,
}

#[derive(Serialize, Deserialize)]
pub(super) struct Binding {
    root: String,
    runtime: String,
    id: String,
    previous: Option<i64>,
    pub destroying: bool,
}

fn latest(tx: &Transaction, owner: &str, id: &str) -> Result<Lease> {
    let record: String = tx.query_row(
        "SELECT record FROM desktops WHERE owner=? AND json_extract(record,'$.binding.id')=? ORDER BY ticket DESC LIMIT 1",
        params![owner,id], |row| row.get(0),
    )?;
    Ok(serde_json::from_str(&record)?)
}

pub(super) fn bind(
    tx: &Transaction,
    h: &Host,
    owner: &str,
    actor: &str,
    p: &Profile,
    r: &Request,
) -> Result<Option<Binding>> {
    let Some(image) = &p.fixed else {
        return Ok(None);
    };
    if !cfg!(all(target_os = "linux", target_arch = "x86_64"))
        || image.os != "linux"
        || image.isolation != "landlock"
        || p.mode != "batch"
        || !r.volume.is_empty()
        || image.digest.len() != 64
        || !image
            .digest
            .bytes()
            .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
        || !h
            .allowed
            .get(owner)
            .is_some_and(|items| items.contains(&image.digest))
    {
        return Err("unsupported".into());
    }
    let id = if r.space.is_empty() && r.generation.is_none() {
        tx.query_row("SELECT lower(hex(randomblob(16)))", [], |row| row.get(0))?
    } else {
        let old = latest(tx, owner, &r.space)?;
        if old.state != "released"
            || old.controller != actor
            || old.node != h.node
            || old.spec != *p
            || Some(old.ticket) != r.generation
        {
            return Err("fenced".into());
        }
        r.space.clone()
    };
    Ok(Some(Binding {
        root: h.root.clone(),
        runtime: h.runtime.clone(),
        id,
        previous: r.generation,
        destroying: false,
    }))
}

pub(super) fn authorize(
    tx: &Transaction,
    h: &Host,
    actor: &str,
    l: &Lease,
    r: &Request,
) -> Result<()> {
    let (Some(binding), Some(image)) = (&l.binding, &l.spec.fixed) else {
        if l.binding.is_some()
            || l.spec.fixed.is_some()
            || !r.space.is_empty()
            || r.generation.is_some()
        {
            return Err("fenced".into());
        }
        return Ok(());
    };
    let acquire = r.op == "acquire";
    let expected = if acquire {
        binding.previous
    } else {
        Some(l.ticket)
    };
    if binding.root != h.root
        || binding.runtime != h.runtime
        || actor != l.controller
        || r.generation != expected
        || r.space
            != if expected.is_some() {
                binding.id.as_str()
            } else {
                ""
            }
        || (l.state == "released" && latest(tx, &l.owner, &binding.id)?.ticket != l.ticket)
    {
        return Err("fenced".into());
    }
    if !r.target.is_empty()
        || !matches!(
            r.op.as_str(),
            "acquire"
                | "poll"
                | "run"
                | "export"
                | "heartbeat"
                | "status"
                | "cancel"
                | "release"
                | "expire"
                | "reconcile"
        )
    {
        return Err("unsupported".into());
    }
    if matches!(r.op.as_str(), "acquire" | "poll" | "heartbeat" | "run")
        && (h.profiles.get(&l.profile) != Some(&l.spec)
            || !h
                .allowed
                .get(&l.owner)
                .is_some_and(|items| items.contains(&image.digest))
            || (r.op == "run" && r.digest != image.digest))
    {
        return Err("revision".into());
    }
    Ok(())
}

pub(super) fn receipt(l: &Lease) -> Option<Value> {
    let binding = l.binding.as_ref()?;
    let image = l.spec.fixed.as_ref()?;
    let teardown = match l.state.as_str() {
        "released" if binding.destroying => "confirmed",
        "released" => "unprovisioned",
        "quarantine" => "held",
        _ => "pending",
    };
    Some(
        json!({"space":binding.id,"generation":l.ticket,"image":image.digest,"os":image.os,"teardown":teardown}),
    )
}
