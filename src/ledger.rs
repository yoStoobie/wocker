use rusqlite::{Connection, OptionalExtension, TransactionBehavior, params};
use serde::{Deserialize, Serialize};
use std::{path::Path, time::Duration};

pub mod recovery;

#[derive(Debug, Deserialize, PartialEq, Eq, Clone, Copy)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct Budget {
    pub cpu: u32,
    pub memory_mi_b: u32,
    pub scratch_mi_b: u32,
}

#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct Reservation {
    pub attempt: String,
    pub key: String,
    pub budget: Budget,
}

#[derive(Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct LeaseHandle {
    pub environment_id: i64,
    pub generation: i64,
    pub expires_at: i64,
    pub state: String,
}

#[derive(Debug, PartialEq, Eq)]
pub enum Refusal {
    InvalidRequest,
    Conflict,
    Capacity,
    Stale,
    Missing,
    Unavailable,
    Unsupported,
    Uncertain,
}

impl From<rusqlite::Error> for Refusal {
    fn from(error: rusqlite::Error) -> Self {
        match error.sqlite_error_code() {
            Some(rusqlite::ErrorCode::DatabaseBusy | rusqlite::ErrorCode::DatabaseLocked) => {
                Self::Capacity
            }
            _ => Self::Unavailable,
        }
    }
}

pub struct Ledger(Connection);

impl Ledger {
    pub fn open(path: &Path) -> rusqlite::Result<Self> {
        let mut conn = Connection::open(path)?;
        conn.busy_timeout(Duration::from_secs(2))?;
        conn.pragma_update(None, "synchronous", "FULL")?;
        conn.pragma_update(None, "foreign_keys", true)?;
        let tx = conn.transaction_with_behavior(TransactionBehavior::Immediate)?;
        match tx.pragma_query_value(None, "user_version", |row| row.get::<_, i64>(0))? {
            0 => {
                tx.execute_batch(include_str!("../migrations/0001_leases.sql"))?;
                tx.execute_batch(include_str!("../migrations/0002_operation_journal.sql"))?;
            }
            1 => tx.execute_batch(include_str!("../migrations/0002_operation_journal.sql"))?,
            2 => {}
            _ => return Err(rusqlite::Error::InvalidQuery),
        }
        tx.commit()?;
        Ok(Self(conn))
    }

    pub fn has_reservations(&self) -> rusqlite::Result<bool> {
        self.0
            .query_row("SELECT EXISTS(SELECT 1 FROM leases)", [], |row| row.get(0))
    }

    pub fn acquire(
        &mut self,
        project: &str,
        owner: &str,
        request: &Reservation,
        now: i64,
    ) -> Result<LeaseHandle, Refusal> {
        let Budget {
            cpu,
            memory_mi_b,
            scratch_mi_b,
        } = request.budget;
        if now <= 0
            || [cpu, memory_mi_b, scratch_mi_b].contains(&0)
            || [&request.attempt, &request.key]
                .iter()
                .any(|value| value.trim().is_empty() || value.len() > 128)
        {
            return Err(Refusal::InvalidRequest);
        }
        let expires_at = now.checked_add(900).ok_or(Refusal::InvalidRequest)?;
        let tx = self
            .0
            .transaction_with_behavior(TransactionBehavior::Immediate)?;
        let replay = tx.query_row(
            "SELECT environment_id,generation,expires_at,state,attempt,cpu,memory_mib,scratch_mib
             FROM leases WHERE project=?1 AND owner_sid=?2 AND idempotency_key=?3",
            params![project, owner, request.key],
            |row| Ok((read_handle(row)?, row.get::<_, String>(4)?, Budget {
                cpu: row.get(5)?, memory_mi_b: row.get(6)?, scratch_mi_b: row.get(7)?,
            })),
        ).optional()?;
        if let Some((handle, attempt, budget)) = replay {
            if attempt != request.attempt || budget != request.budget {
                return Err(Refusal::Conflict);
            }
            if handle.expires_at <= now
                || matches!(handle.state.as_str(), "released" | "quarantined")
            {
                return Err(Refusal::Stale);
            }
            return Ok(handle);
        }
        if tx.query_row(
            "SELECT EXISTS(SELECT 1 FROM leases WHERE state <> 'released')",
            [],
            |row| row.get::<_, bool>(0),
        )? {
            return Err(Refusal::Capacity);
        }
        let handle = tx.query_row(
            "INSERT INTO leases
             (project,owner_sid,attempt,idempotency_key,generation,expires_at,operation,state,cpu,memory_mib,scratch_mib)
             VALUES (?1,?2,?3,?4,1,?5,'acquire','reserved',?6,?7,?8)
             RETURNING environment_id,generation,expires_at,state",
            params![project, owner, request.attempt, request.key, expires_at, cpu, memory_mi_b, scratch_mi_b],
            read_handle,
        )?;
        recovery::event(&tx, (&handle).into(), "reserved", None)?;
        tx.commit()?;
        Ok(handle)
    }

    pub fn inspect(
        &self,
        project: &str,
        owner: &str,
        environment_id: i64,
        generation: i64,
        now: i64,
    ) -> Result<LeaseHandle, Refusal> {
        let handle = self
            .0
            .query_row(
                "SELECT environment_id,generation,expires_at,state FROM leases
             WHERE project=?1 AND owner_sid=?2 AND environment_id=?3",
                params![project, owner, environment_id],
                read_handle,
            )
            .optional()?
            .ok_or(Refusal::Missing)?;
        if generation != handle.generation || now <= 0 || handle.expires_at <= now {
            return Err(Refusal::Stale);
        }
        Ok(handle)
    }
}

fn read_handle(row: &rusqlite::Row<'_>) -> rusqlite::Result<LeaseHandle> {
    Ok(LeaseHandle {
        environment_id: row.get(0)?,
        generation: row.get(1)?,
        expires_at: row.get(2)?,
        state: row.get(3)?,
    })
}
