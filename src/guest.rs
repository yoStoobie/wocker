#![cfg(any(windows, test))]

use serde::{Deserialize, Serialize, de::DeserializeOwned};
use std::io::{self, Read, Write};
use subtle::ConstantTimeEq;

#[cfg(windows)]
pub mod windows;

const MAX_FRAME: usize = 2048;

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
struct Bootstrap {
    environment_id: u64,
    generation: u64,
    child: String,
    credential: String,
}

impl Bootstrap {
    fn valid(&self) -> bool {
        self.environment_id > 0
            && self.generation > 0
            && child_id(&self.child).is_some()
            && self.credential.len() == 64
            && self.credential.bytes().all(|byte| byte.is_ascii_hexdigit())
    }
}

fn child_id(value: &str) -> Option<u128> {
    if value.len() != 36 {
        return None;
    }
    let mut digits = String::with_capacity(32);
    for (index, byte) in value.bytes().enumerate() {
        if matches!(index, 8 | 13 | 18 | 23) {
            if byte != b'-' {
                return None;
            }
        } else if byte.is_ascii_hexdigit() {
            digits.push(char::from(byte));
        } else {
            return None;
        }
    }
    let id = u128::from_str_radix(&digits, 16).ok()?;
    (id != 0).then_some(id)
}

fn read_frame<T: DeserializeOwned>(input: &mut impl Read) -> io::Result<T> {
    let mut prefix = [0u8; 2];
    input.read_exact(&mut prefix)?;
    let length = usize::from(u16::from_be_bytes(prefix));
    if length == 0 || length > MAX_FRAME {
        return Err(io::ErrorKind::InvalidData.into());
    }
    let mut buffer = [0u8; MAX_FRAME];
    input.read_exact(&mut buffer[..length])?;
    serde_json::from_slice(&buffer[..length]).map_err(|_| io::ErrorKind::InvalidData.into())
}

fn write_frame<T: Serialize>(output: &mut impl Write, value: &T) -> io::Result<()> {
    let bytes = serde_json::to_vec(value).map_err(|_| io::ErrorKind::InvalidData)?;
    if bytes.len() > MAX_FRAME {
        return Err(io::ErrorKind::InvalidData.into());
    }
    output.write_all(&(bytes.len() as u16).to_be_bytes())?;
    output.write_all(&bytes)?;
    output.flush()
}

struct Handshake {
    expected: Option<Bootstrap>,
}

impl Handshake {
    fn verify(&mut self, peer: u128, offered: &Bootstrap) -> io::Result<()> {
        let expected = self
            .expected
            .as_ref()
            .ok_or(io::ErrorKind::PermissionDenied)?;
        if !expected.valid()
            || !offered.valid()
            || child_id(&expected.child) != Some(peer)
            || child_id(&offered.child) != Some(peer)
            || expected.environment_id != offered.environment_id
            || expected.generation != offered.generation
            || !bool::from(
                expected
                    .credential
                    .as_bytes()
                    .ct_eq(offered.credential.as_bytes()),
            )
        {
            return Err(io::ErrorKind::PermissionDenied.into());
        }
        self.expected = None;
        Ok(())
    }
}

#[derive(Deserialize, Serialize)]
struct Ack {
    accepted: bool,
}

#[derive(Deserialize, Serialize)]
struct Tools {
    agent_version: String,
}

fn accept_report(
    connection: &mut (impl Read + Write),
    handshake: &mut Handshake,
    peer: u128,
    consume: impl FnOnce() -> io::Result<()>,
) -> io::Result<Readiness> {
    let offered = read_frame(connection)?;
    handshake.verify(peer, &offered)?;
    consume()?;
    write_frame(connection, &Ack { accepted: true })?;
    let tools: Tools = read_frame(connection)?;
    if tools.agent_version.is_empty()
        || tools.agent_version.len() > 32
        || !tools
            .agent_version
            .bytes()
            .all(|byte| byte.is_ascii_digit() || byte == b'.')
    {
        return Err(io::ErrorKind::InvalidData.into());
    }
    Ok(Readiness::new(tools))
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct Readiness {
    tool_version: Option<String>,
    desktop: &'static str,
    connected: bool,
}

impl Readiness {
    fn new(tools: Tools) -> Self {
        Self {
            tool_version: Some(tools.agent_version),
            desktop: "unknown",
            connected: true,
        }
    }

    fn disconnect(&mut self) {
        self.connected = false;
        self.tool_version = None;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn ticket() -> Bootstrap {
        Bootstrap {
            environment_id: 12,
            generation: 4,
            child: "84359004-8b45-4d18-8edf-4b9be190a899".into(),
            credential: "b9".repeat(32),
        }
    }

    #[test]
    fn handshake_requires_child_peer_generation_and_one_use_credential() {
        let mut peer = ticket();
        let id = child_id(&peer.child).unwrap();
        let mut handshake = Handshake {
            expected: Some(ticket()),
        };
        assert!(handshake.verify(5, &peer).is_err());
        peer.generation -= 1;
        assert!(handshake.verify(id, &peer).is_err());
        peer.generation += 1;
        peer.credential = "11".repeat(32);
        assert!(handshake.verify(id, &peer).is_err());
        assert!(handshake.verify(id, &ticket()).is_ok());
        assert!(handshake.verify(id, &ticket()).is_err());
    }

    #[test]
    fn framing_preserves_bootstrap_and_rejects_oversize_or_truncated_messages() {
        let mut buffer = Vec::new();
        write_frame(&mut buffer, &ticket()).unwrap();
        let offered: Bootstrap = read_frame(&mut &buffer[..]).unwrap();
        assert_eq!(offered.generation, 4);
        assert!(read_frame::<Bootstrap>(&mut &[8u8, 1][..]).is_err());
        assert!(read_frame::<Bootstrap>(&mut &buffer[..6]).is_err());
    }

    #[test]
    fn framed_handshake_consumes_credential_and_disconnect_invalidates_readiness() {
        struct Connection {
            input: std::io::Cursor<Vec<u8>>,
            output: Vec<u8>,
        }
        impl Read for Connection {
            fn read(&mut self, bytes: &mut [u8]) -> io::Result<usize> {
                self.input.read(bytes)
            }
        }
        impl Write for Connection {
            fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
                self.output.write(bytes)
            }
            fn flush(&mut self) -> io::Result<()> {
                Ok(())
            }
        }
        let mut bytes = Vec::new();
        write_frame(&mut bytes, &ticket()).unwrap();
        write_frame(
            &mut bytes,
            &Tools {
                agent_version: "0.1.0".into(),
            },
        )
        .unwrap();
        let mut connection = Connection {
            input: std::io::Cursor::new(bytes),
            output: Vec::new(),
        };
        let mut handshake = Handshake {
            expected: Some(ticket()),
        };
        let mut consumed = false;
        let mut readiness = accept_report(
            &mut connection,
            &mut handshake,
            child_id(&ticket().child).unwrap(),
            || {
                consumed = true;
                Ok(())
            },
        )
        .unwrap();
        assert!(consumed);
        assert!(
            read_frame::<Ack>(&mut connection.output.as_slice())
                .unwrap()
                .accepted
        );
        assert!(readiness.connected);
        assert_eq!(readiness.desktop, "unknown");
        readiness.disconnect();
        assert!(!readiness.connected);
        assert!(readiness.tool_version.is_none());
    }
}
