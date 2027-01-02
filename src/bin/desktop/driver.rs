use super::*;

pub(super) fn driver(
    host: &Host,
    config: &str,
    l: &Lease,
    action: &str,
    r: &Request,
) -> Result<Value> {
    let mut job = serde_json::to_value(l)?;
    if l.binding.is_some() {
        let mut nonce = [0u8; 32];
        std::fs::File::open("/dev/urandom")?.read_exact(&mut nonce)?;
        job["proof"] = json!([l.ticket, l.seq, action, nonce]);
    }
    let mut child = Command::new(if cfg!(windows) {
        "python.exe"
    } else {
        "python3"
    })
    .args(["-I", &host.runtime])
    .stdin(Stdio::piped())
    .stdout(Stdio::piped())
    .stderr(Stdio::null())
    .spawn()?;
    job["config"] = json!(config);
    job["action"] = json!(action);
    job["input"] = json!(r.target);
    job["build"] = json!(r.digest);
    child
        .stdin
        .take()
        .unwrap()
        .write_all(&serde_json::to_vec(&job)?)?;
    let out = child.wait_with_output()?;
    if !out.status.success() || out.stdout.len() > 131072 {
        return Err("provider".into());
    }
    let mut reply: Value = serde_json::from_slice(&out.stdout)?;
    if l.binding.is_some()
        && reply
            .as_object_mut()
            .and_then(|obj| obj.remove("proof"))
            .as_ref()
            != Some(&job["proof"])
    {
        return Err("provider".into());
    }
    if reply["ok"] != true && !(action == "create" && reply["unsupported"] == true) {
        return Err("provider".into());
    }
    Ok(reply)
}
