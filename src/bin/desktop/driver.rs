use super::*;

#[derive(Default)]
pub(super) struct Session {
    child: Option<std::process::Child>,
    identity: String,
}

impl Session {
    fn close(&mut self) -> std::io::Result<()> {
        if let Some(mut child) = self.child.take() {
            drop(child.stdin.take());
            if !child.wait()?.success() {
                return Err(std::io::Error::other("provider"));
            }
        }
        Ok(())
    }

    fn exchange(
        &mut self,
        command: &mut Command,
        identity: String,
        request: &[u8],
    ) -> Result<Vec<u8>> {
        if self.identity != identity {
            self.close()?;
            self.identity = identity;
        }
        if self.child.is_none() {
            self.child = Some(command.arg("--stream").spawn()?);
        }
        let child = self.child.as_mut().unwrap();
        let input = child.stdin.as_mut().unwrap();
        input.write_all(request)?;
        input.write_all(b"\n")?;
        let mut response = Vec::new();
        let output = child.stdout.as_mut().unwrap();
        std::io::BufReader::new(output.take(131074)).read_until(b'\n', &mut response)?;
        if response.pop() != Some(b'\n') {
            return Err("provider".into());
        }
        Ok(response)
    }
}

impl Drop for Session {
    fn drop(&mut self) {
        let _ = self.close();
    }
}

pub(super) fn driver(
    host: &Host,
    config: &str,
    l: &Lease,
    action: &str,
    r: &Request,
    session: Option<&mut Session>,
) -> Result<Value> {
    let mut command = Command::new(if cfg!(windows) {
        "python.exe"
    } else {
        "python3"
    });
    command.arg("-I");
    if std::path::Path::new(&host.runtime).ends_with("local.py") {
        command.arg("-S");
    }
    command
        .arg(&host.runtime)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null());
    let mut job = serde_json::to_value(l)?;
    if l.binding.is_some() {
        let mut nonce = [0u8; 32];
        std::fs::File::open("/dev/urandom")?.read_exact(&mut nonce)?;
        job["proof"] = json!([l.ticket, l.seq, action, nonce]);
    }
    job["config"] = json!(config);
    job["action"] = json!(action);
    job["input"] = json!(r.target);
    job["build"] = json!(r.digest);
    let request = serde_json::to_vec(&job)?;
    let bytes = if let Some(session) = session.filter(|_| {
        l.binding.is_none()
            && l.volume.is_empty()
            && l.spec.mode == "batch"
            && std::path::Path::new(&host.runtime).ends_with("local.py")
    }) {
        let identity = json!([
            host.runtime,
            host.db,
            host.node,
            l.ticket,
            l.name,
            l.owner,
            l.controller,
            l.key
        ])
        .to_string();
        let response = session.exchange(&mut command, identity, &request)?;
        if action == "destroy" {
            session.close()?;
        }
        response
    } else {
        let mut child = command.spawn()?;
        child.stdin.take().unwrap().write_all(&request)?;
        let out = child.wait_with_output()?;
        if !out.status.success() {
            return Err("provider".into());
        }
        out.stdout
    };
    if bytes.len() > 131072 {
        return Err("provider".into());
    }
    let mut reply: Value = serde_json::from_slice(&bytes)?;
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
