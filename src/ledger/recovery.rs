use super::{LeaseHandle, Ledger, Refusal, read_handle};
use rusqlite::{Connection, TransactionBehavior, params};
use serde::Serialize;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Identity {
    pub id: i64,
    pub generation: i64,
}

impl From<&LeaseHandle> for Identity {
    fn from(lease: &LeaseHandle) -> Self {
        Self {
            id: lease.environment_id,
            generation: lease.generation,
        }
    }
}

pub enum Observation {
    Owned(Identity, String),
    Absent,
    Unknown,
}

pub trait PreparationProvider {
    fn supports_preparation(&self) -> bool;
    fn prepare(&mut self, owner: Identity) -> Observation;
    fn observe(&mut self, owner: Identity) -> Observation;
}

pub struct UnconfiguredProvider;

impl PreparationProvider for UnconfiguredProvider {
    fn supports_preparation(&self) -> bool {
        false
    }
    fn prepare(&mut self, _: Identity) -> Observation {
        Observation::Unknown
    }
    fn observe(&mut self, _: Identity) -> Observation {
        Observation::Unknown
    }
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct Watch {
    pub handle: LeaseHandle,
    pub cursor: i64,
    pub reset: bool,
    pub events: Vec<Event>,
}

#[derive(Serialize)]
pub struct Event {
    pub sequence: i64,
    pub state: String,
    pub reason: Option<String>,
}

impl Ledger {
    pub fn prepare(
        &mut self,
        project: &str,
        caller: &str,
        id: Identity,
        now: i64,
        provider: &mut dyn PreparationProvider,
    ) -> Result<LeaseHandle, Refusal> {
        let lease = self.inspect(project, caller, id.id, id.generation, now)?;
        if !provider.supports_preparation() {
            return Err(Refusal::Unsupported);
        }
        if lease.state == "ready" {
            return Ok(lease);
        }
        if lease.state != "reserved" {
            return Err(Refusal::Stale);
        }
        let tx = self
            .0
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        if tx.execute(
            "UPDATE leases SET state='preparing'
             WHERE environment_id=?1 AND generation=?2 AND state='reserved' AND expires_at>?3",
            params![id.id, id.generation, now],
        )? != 1
        {
            return Err(Refusal::Stale);
        }
        tx.execute(
            "INSERT INTO preparation_intents(environment_id,generation) VALUES (?1,?2)",
            params![id.id, id.generation],
        )?;
        event(&tx, id, "preparing", None)?;
        tx.commit()?;

        self.record(id, now, provider.prepare(id))?;
        let result = self.inspect(project, caller, id.id, id.generation, now)?;
        if result.state == "quarantined" {
            Err(Refusal::Uncertain)
        } else {
            Ok(result)
        }
    }

    pub fn reconcile(
        &mut self,
        provider: &mut dyn PreparationProvider,
        now: i64,
    ) -> rusqlite::Result<()> {
        if now <= 0 {
            return Err(rusqlite::Error::InvalidQuery);
        }
        let pending = {
            let mut stmt = self.0.prepare(
                "SELECT environment_id,generation FROM preparation_intents
                 WHERE outcome IS NULL ORDER BY environment_id,generation",
            )?;
            stmt.query_map([], identity)?
                .collect::<rusqlite::Result<Vec<_>>>()?
        };
        for id in pending {
            self.record(id, now, provider.observe(id))?;
        }
        let tx = self
            .0
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        let expired = {
            let mut stmt = tx.prepare(
                "UPDATE leases SET state='released'
                 WHERE state='reserved' AND expires_at<=?1
                 AND NOT EXISTS (SELECT 1 FROM preparation_intents i WHERE i.environment_id=leases.environment_id)
                 RETURNING environment_id,generation",
            )?;
            stmt.query_map([now], identity)?
                .collect::<rusqlite::Result<Vec<_>>>()?
        };
        for id in expired {
            event(&tx, id, "released", Some("reservation-expired"))?;
        }
        tx.commit()
    }

    fn record(&mut self, id: Identity, now: i64, observation: Observation) -> rusqlite::Result<()> {
        let tx = self
            .0
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        let expiry: i64 = tx.query_row(
            "SELECT expires_at FROM leases WHERE environment_id=?1 AND generation=?2 AND state='preparing'",
            params![id.id,id.generation], |row| row.get(0),
        )?;
        let (state, reason, resource) = match observation {
            Observation::Owned(owner, resource) if owner == id && !resource.is_empty() => {
                if now < expiry {
                    ("ready", None, Some(resource))
                } else {
                    (
                        "quarantined",
                        Some("lease-expired-with-resource"),
                        Some(resource),
                    )
                }
            }
            Observation::Owned(_, resource) => {
                ("quarantined", Some("ownership-unverified"), Some(resource))
            }
            Observation::Absent => ("quarantined", Some("outcome-unconfirmed"), None),
            Observation::Unknown => ("quarantined", Some("ownership-unverified"), None),
        };
        if tx.execute(
            "UPDATE preparation_intents SET outcome=?3,resource_id=?4
             WHERE environment_id=?1 AND generation=?2 AND outcome IS NULL",
            params![id.id, id.generation, state, resource],
        )? != 1
        {
            return Err(rusqlite::Error::InvalidQuery);
        }
        tx.execute(
            "UPDATE leases SET state=?3 WHERE environment_id=?1 AND generation=?2",
            params![id.id, id.generation, state],
        )?;
        event(&tx, id, state, reason)?;
        tx.commit()
    }

    pub fn watch(
        &self,
        project: &str,
        caller: &str,
        id: Identity,
        after: i64,
    ) -> Result<Watch, Refusal> {
        let tx = self.0.unchecked_transaction()?;
        let handle = tx
            .query_row(
                "SELECT environment_id,generation,expires_at,state FROM leases
             WHERE environment_id=?1 AND generation=?2 AND project=?3 AND owner_sid=?4",
                params![id.id, id.generation, project, caller],
                read_handle,
            )
            .map_err(|error| match error {
                rusqlite::Error::QueryReturnedNoRows => Refusal::Missing,
                error => error.into(),
            })?;
        let reset = after != 0 && !tx.query_row(
            "SELECT EXISTS(SELECT 1 FROM lease_events WHERE environment_id=?1 AND generation=?2 AND sequence=?3)",
            params![id.id,id.generation,after], |row| row.get::<_,bool>(0),
        )?;
        let events = if reset {
            Vec::new()
        } else {
            let mut stmt = tx.prepare(
                "SELECT sequence,state,reason FROM lease_events
                 WHERE environment_id=?1 AND generation=?2 AND sequence>?3 ORDER BY sequence LIMIT 16",
            )?;
            stmt.query_map(params![id.id, id.generation, after], |row| {
                Ok(Event {
                    sequence: row.get(0)?,
                    state: row.get(1)?,
                    reason: row.get(2)?,
                })
            })?
            .collect::<rusqlite::Result<Vec<_>>>()?
        };
        let cursor = if reset {
            tx.query_row(
                "SELECT COALESCE(MAX(sequence),0) FROM lease_events
                          WHERE environment_id=?1 AND generation=?2",
                params![id.id, id.generation],
                |row| row.get(0),
            )?
        } else {
            events.last().map_or(after, |event| event.sequence)
        };
        tx.commit()?;
        Ok(Watch {
            handle,
            cursor,
            reset,
            events,
        })
    }
}

fn identity(row: &rusqlite::Row<'_>) -> rusqlite::Result<Identity> {
    Ok(Identity {
        id: row.get(0)?,
        generation: row.get(1)?,
    })
}

pub(super) fn event(
    conn: &Connection,
    id: Identity,
    state: &str,
    reason: Option<&str>,
) -> rusqlite::Result<()> {
    conn.execute(
        "INSERT INTO lease_events(environment_id,generation,state,reason) VALUES (?1,?2,?3,?4)",
        params![id.id, id.generation, state, reason],
    )?;
    Ok(())
}
