//! Cross-process compile-slot broker for decompdecomp workers (`py-deep-lanes`, app server, etc.).
//!
//! Previously, every compile in a `py-deep-lanes` worker sent `compile-request` / `compile-release`
//! over stdout/stdin to the main `python3.12` process, waking its GIL hundreds of times per second.
//! This broker runs on a loopback TCP listener inside `decomp-mcp-gateway` with `TCP_NODELAY` and
//! newline-delimited JSON messages:
//!
//! - Global concurrency limit + `capacity(count, foreground_reserve)` overrides (foreground compiles
//!   get priority and can use the reserved foreground slots even when background sweeps are saturated).
//! - Named fair-share groups (`group_set`, `acquire` with `group` + optional `group_limit`), matching
//!   `decompnet.compile_admission.Admission` / `Group` semantics.
//! - Race-free unified `release`: releasing a pending lease cancels it; releasing a granted lease
//!   frees the slot immediately.
//! - Automatic disconnect cleanup: when a worker process exits or is `SIGKILL`ed, the OS closes its
//!   socket and this broker immediately releases all leases, cancels all waiters, and removes all
//!   capacity overrides owned by that connection, waking any waiting clients.

use std::collections::{HashMap, VecDeque};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex, OnceLock};
use std::time::Duration;

use serde_json::{json, Value};
use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};
use tokio::net::{TcpListener, TcpStream};
use tokio::sync::mpsc;

const AUTH_TIMEOUT: Duration = Duration::from_secs(5);

#[derive(Debug, Clone)]
struct GroupState {
    limit: usize,
    active: usize,
}

#[derive(Debug, Clone)]
struct LeaseInfo {
    group: Option<String>,
}

#[derive(Debug, Clone)]
struct Waiter {
    conn_id: u64,
    lease: u64,
    group: Option<String>,
}

struct State {
    default_limit: usize,
    active: usize,
    /// `(conn_id, cap_id) -> (count, foreground_reserve)`
    capacities: HashMap<(u64, u64), (usize, usize)>,
    groups: HashMap<String, GroupState>,
    /// `(conn_id, lease_id) -> LeaseInfo`
    granted: HashMap<(u64, u64), LeaseInfo>,
    foreground: VecDeque<Waiter>,
    background: VecDeque<Waiter>,
    clients: HashMap<u64, mpsc::UnboundedSender<String>>,
    total_grants: u64,
    total_releases: u64,
    total_cancellations: u64,
    total_disconnect_cleanups: u64,
}

impl State {
    fn new(default_limit: usize) -> Self {
        Self {
            default_limit: default_limit.max(1),
            active: 0,
            capacities: HashMap::new(),
            groups: HashMap::new(),
            granted: HashMap::new(),
            foreground: VecDeque::new(),
            background: VecDeque::new(),
            clients: HashMap::new(),
            total_grants: 0,
            total_releases: 0,
            total_cancellations: 0,
            total_disconnect_cleanups: 0,
        }
    }

    fn limit(&self) -> usize {
        self.capacities
            .values()
            .map(|(count, reserve)| count.saturating_add(*reserve))
            .max()
            .unwrap_or(0)
            .max(self.default_limit)
    }

    fn background_limit(&self) -> usize {
        self.capacities
            .values()
            .map(|(count, _)| *count)
            .max()
            .unwrap_or(0)
            .max(self.default_limit)
    }

    /// Grant as many waiting requests as capacity and group limits allow.
    /// Returns `(conn_id, json_line)` notifications to send after releasing the lock.
    fn dispatch(&mut self) -> Vec<(u64, String)> {
        let mut notifications = Vec::new();
        for is_background in [false, true] {
            let limit = if is_background {
                self.background_limit()
            } else {
                self.limit()
            };
            let queue = if is_background {
                &mut self.background
            } else {
                &mut self.foreground
            };
            let count = queue.len();
            for _ in 0..count {
                if self.active >= limit {
                    break;
                }
                let Some(waiter) = queue.pop_front() else {
                    break;
                };
                if !self.clients.contains_key(&waiter.conn_id) {
                    continue;
                }
                if let Some(ref group_name) = waiter.group {
                    if let Some(group) = self.groups.get(group_name) {
                        if group.active >= group.limit {
                            queue.push_back(waiter);
                            continue;
                        }
                    }
                }
                self.active += 1;
                if let Some(ref group_name) = waiter.group {
                    if let Some(group) = self.groups.get_mut(group_name) {
                        group.active += 1;
                    }
                }
                self.granted.insert(
                    (waiter.conn_id, waiter.lease),
                    LeaseInfo { group: waiter.group },
                );
                self.total_grants += 1;
                notifications.push((
                    waiter.conn_id,
                    format!("{{\"op\":\"grant\",\"lease\":{}}}\n", waiter.lease),
                ));
            }
        }
        notifications
    }

    fn is_pending(&self, conn_id: u64, lease: u64) -> bool {
        self.foreground
            .iter()
            .chain(self.background.iter())
            .any(|w| w.conn_id == conn_id && w.lease == lease)
    }

    fn remove_pending(&mut self, conn_id: u64, lease: u64) -> bool {
        for queue in [&mut self.foreground, &mut self.background] {
            if let Some(pos) = queue
                .iter()
                .position(|w| w.conn_id == conn_id && w.lease == lease)
            {
                queue.remove(pos);
                return true;
            }
        }
        false
    }
}

pub struct CompileSlots {
    state: Mutex<State>,
    secret: Option<String>,
    next_conn_id: AtomicU64,
    port: OnceLock<u16>,
}

impl CompileSlots {
    pub fn new(default_limit: usize, secret: Option<String>) -> Self {
        Self {
            state: Mutex::new(State::new(default_limit)),
            secret,
            next_conn_id: AtomicU64::new(1),
            port: OnceLock::new(),
        }
    }

    pub async fn bind(self: Arc<Self>, listen: &str) -> std::io::Result<u16> {
        let listener = TcpListener::bind(listen).await?;
        let port = listener.local_addr()?.port();
        let _ = self.port.set(port);
        tokio::spawn(async move {
            loop {
                match listener.accept().await {
                    Ok((stream, _peer)) => {
                        let _ = stream.set_nodelay(true);
                        let broker = self.clone();
                        tokio::spawn(async move {
                            handle_connection(broker, stream).await;
                        });
                    }
                    Err(error) => {
                        eprintln!("decomp-mcp-gateway: compile-slots accept error: {error}");
                        tokio::time::sleep(Duration::from_millis(50)).await;
                    }
                }
            }
        });
        Ok(port)
    }

    pub fn health(&self) -> Value {
        let state = self.state.lock().unwrap();
        json!({
            "port": self.port.get().copied(),
            "active": state.active,
            "limit": state.limit(),
            "background_limit": state.background_limit(),
            "default_limit": state.default_limit,
            "clients": state.clients.len(),
            "groups": state.groups.len(),
            "waiting_foreground": state.foreground.len(),
            "waiting_background": state.background.len(),
            "grants": state.total_grants,
            "releases": state.total_releases,
            "cancellations": state.total_cancellations,
            "disconnect_cleanups": state.total_disconnect_cleanups,
        })
    }

    fn send_all(&self, notifications: Vec<(u64, String)>) {
        if notifications.is_empty() {
            return;
        }
        let state = self.state.lock().unwrap();
        for (conn_id, line) in notifications {
            if let Some(tx) = state.clients.get(&conn_id) {
                let _ = tx.send(line);
            }
        }
    }

    fn register(&self, tx: mpsc::UnboundedSender<String>) -> u64 {
        let conn_id = self.next_conn_id.fetch_add(1, Ordering::Relaxed);
        let mut state = self.state.lock().unwrap();
        state.clients.insert(conn_id, tx);
        conn_id
    }

    fn disconnect(&self, conn_id: u64) {
        let notifications = {
            let mut state = self.state.lock().unwrap();
            state.clients.remove(&conn_id);

            let owned_leases: Vec<u64> = state
                .granted
                .keys()
                .filter(|(c, _)| *c == conn_id)
                .map(|(_, lease)| *lease)
                .collect();
            for lease in owned_leases {
                if let Some(info) = state.granted.remove(&(conn_id, lease)) {
                    state.active = state.active.saturating_sub(1);
                    if let Some(ref group_name) = info.group {
                        if let Some(group) = state.groups.get_mut(group_name) {
                            group.active = group.active.saturating_sub(1);
                        }
                    }
                    state.total_disconnect_cleanups += 1;
                }
            }

            state.foreground.retain(|w| w.conn_id != conn_id);
            state.background.retain(|w| w.conn_id != conn_id);
            state.capacities.retain(|(c, _), _| *c != conn_id);
            state.dispatch()
        };
        self.send_all(notifications);
    }

    fn handle_message(&self, conn_id: u64, msg: &Value) -> Option<String> {
        let op = msg.get("op").and_then(Value::as_str)?;
        match op {
            "auth" => Some("{\"op\":\"ok\"}\n".to_string()),
            "configure" => {
                if let Some(limit) = msg.get("default_limit").and_then(Value::as_u64) {
                    let notifications = {
                        let mut state = self.state.lock().unwrap();
                        state.default_limit = (limit as usize).max(1);
                        state.dispatch()
                    };
                    self.send_all(notifications);
                }
                None
            }
            "group_set" => {
                let name = msg.get("group").and_then(Value::as_str)?;
                let limit = msg.get("limit").and_then(Value::as_u64)? as usize;
                let notifications = {
                    let mut state = self.state.lock().unwrap();
                    let entry = state.groups.entry(name.to_string()).or_insert(GroupState {
                        limit: limit.max(1),
                        active: 0,
                    });
                    entry.limit = limit.max(1);
                    state.dispatch()
                };
                self.send_all(notifications);
                None
            }
            "group_delete" => {
                if let Some(name) = msg.get("group").and_then(Value::as_str) {
                    let mut state = self.state.lock().unwrap();
                    let can_remove = state.groups.get(name).map_or(false, |g| g.active == 0)
                        && !state
                            .foreground
                            .iter()
                            .chain(state.background.iter())
                            .any(|w| w.group.as_deref() == Some(name));
                    if can_remove {
                        state.groups.remove(name);
                    }
                }
                None
            }
            "capacity_set" => {
                let cap_id = msg.get("id").and_then(Value::as_u64)?;
                let count = msg.get("count").and_then(Value::as_u64)? as usize;
                let reserve = msg
                    .get("foreground_reserve")
                    .and_then(Value::as_u64)
                    .unwrap_or(0) as usize;
                let notifications = {
                    let mut state = self.state.lock().unwrap();
                    state.capacities.insert((conn_id, cap_id), (count, reserve));
                    state.dispatch()
                };
                self.send_all(notifications);
                None
            }
            "capacity_clear" => {
                if let Some(cap_id) = msg.get("id").and_then(Value::as_u64) {
                    let mut state = self.state.lock().unwrap();
                    state.capacities.remove(&(conn_id, cap_id));
                }
                None
            }
            "acquire" => {
                let lease = msg.get("lease").and_then(Value::as_u64)?;
                let group = msg.get("group").and_then(Value::as_str).map(String::from);
                let group_limit = msg
                    .get("group_limit")
                    .and_then(Value::as_u64)
                    .map(|n| (n as usize).max(1));
                let background = msg
                    .get("background")
                    .and_then(Value::as_bool)
                    .unwrap_or(group.is_some());
                let notifications = {
                    let mut state = self.state.lock().unwrap();
                    if state.granted.contains_key(&(conn_id, lease))
                        || state.is_pending(conn_id, lease)
                    {
                        Vec::new()
                    } else {
                        if let (Some(ref name), Some(limit)) = (&group, group_limit) {
                            state.groups.entry(name.clone()).or_insert(GroupState {
                                limit,
                                active: 0,
                            });
                        }
                        let waiter = Waiter {
                            conn_id,
                            lease,
                            group,
                        };
                        if background {
                            state.background.push_back(waiter);
                        } else {
                            state.foreground.push_back(waiter);
                        }
                        state.dispatch()
                    }
                };
                self.send_all(notifications);
                None
            }
            "release" => {
                let lease = msg.get("lease").and_then(Value::as_u64)?;
                let notifications = {
                    let mut state = self.state.lock().unwrap();
                    if let Some(info) = state.granted.remove(&(conn_id, lease)) {
                        state.active = state.active.saturating_sub(1);
                        if let Some(ref group_name) = info.group {
                            if let Some(group) = state.groups.get_mut(group_name) {
                                group.active = group.active.saturating_sub(1);
                            }
                        }
                        state.total_releases += 1;
                        state.dispatch()
                    } else if state.remove_pending(conn_id, lease) {
                        state.total_cancellations += 1;
                        state.dispatch()
                    } else {
                        Vec::new()
                    }
                };
                self.send_all(notifications);
                None
            }
            "stats" => {
                let id = msg.get("id").and_then(Value::as_u64).unwrap_or(0);
                let group_name = msg.get("group").and_then(Value::as_str);
                let state = self.state.lock().unwrap();
                let (group_active, group_limit) = group_name
                    .and_then(|name| state.groups.get(name))
                    .map(|g| (g.active, g.limit))
                    .unwrap_or((0, 0));
                let reply = json!({
                    "op": "stats",
                    "id": id,
                    "active": state.active,
                    "limit": state.limit(),
                    "background_limit": state.background_limit(),
                    "group_active": group_active,
                    "group_limit": group_limit,
                });
                Some(format!("{reply}\n"))
            }
            _ => None,
        }
    }
}

fn constant_time_eq(a: &[u8], b: &[u8]) -> bool {
    if a.len() != b.len() {
        return false;
    }
    let mut diff = 0u8;
    for (x, y) in a.iter().zip(b.iter()) {
        diff |= x ^ y;
    }
    diff == 0
}

async fn handle_connection(broker: Arc<CompileSlots>, stream: TcpStream) {
    let (read_half, mut write_half) = stream.into_split();
    let mut lines = BufReader::new(read_half).lines();

    if let Some(ref expected) = broker.secret {
        let first = match tokio::time::timeout(AUTH_TIMEOUT, lines.next_line()).await {
            Ok(Ok(Some(line))) => line,
            _ => return,
        };
        let authorized = serde_json::from_str::<Value>(&first)
            .ok()
            .filter(|v| v.get("op").and_then(Value::as_str) == Some("auth"))
            .and_then(|v| v.get("token").and_then(Value::as_str).map(String::from))
            .map_or(false, |token| {
                constant_time_eq(token.as_bytes(), expected.as_bytes())
            });
        if !authorized {
            let _ = write_half
                .write_all(b"{\"op\":\"error\",\"message\":\"unauthorized\"}\n")
                .await;
            let _ = write_half.flush().await;
            return;
        }
        if write_half.write_all(b"{\"op\":\"ok\"}\n").await.is_err()
            || write_half.flush().await.is_err()
        {
            return;
        }
    }

    let (tx, mut rx) = mpsc::unbounded_channel::<String>();
    let conn_id = broker.register(tx.clone());

    let writer = tokio::spawn(async move {
        while let Some(first) = rx.recv().await {
            if write_half.write_all(first.as_bytes()).await.is_err() {
                break;
            }
            while let Ok(more) = rx.try_recv() {
                if write_half.write_all(more.as_bytes()).await.is_err() {
                    return;
                }
            }
            if write_half.flush().await.is_err() {
                break;
            }
        }
    });

    while let Ok(Some(line)) = lines.next_line().await {
        if line.is_empty() {
            continue;
        }
        if let Ok(msg) = serde_json::from_str::<Value>(&line) {
            if let Some(reply) = broker.handle_message(conn_id, &msg) {
                let _ = tx.send(reply);
            }
        }
    }

    broker.disconnect(conn_id);
    drop(tx);
    let _ = writer.await;
}

#[cfg(test)]
mod tests {
    use super::*;
    use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};
    use tokio::net::TcpStream;

    async fn connect(
        port: u16,
        token: Option<&str>,
    ) -> (
        tokio::io::Lines<BufReader<tokio::net::tcp::OwnedReadHalf>>,
        tokio::net::tcp::OwnedWriteHalf,
    ) {
        let stream = TcpStream::connect(("127.0.0.1", port)).await.unwrap();
        stream.set_nodelay(true).unwrap();
        let (r, mut w) = stream.into_split();
        let mut lines = BufReader::new(r).lines();
        if let Some(tok) = token {
            let line = format!("{{\"op\":\"auth\",\"token\":\"{tok}\"}}\n");
            w.write_all(line.as_bytes()).await.unwrap();
            w.flush().await.unwrap();
            let reply: Value = serde_json::from_str(&lines.next_line().await.unwrap().unwrap()).unwrap();
            assert_eq!(reply["op"], "ok");
        }
        (lines, w)
    }

    async fn send(w: &mut tokio::net::tcp::OwnedWriteHalf, msg: Value) {
        let text = format!("{msg}\n");
        w.write_all(text.as_bytes()).await.unwrap();
        w.flush().await.unwrap();
    }

    async fn recv(
        lines: &mut tokio::io::Lines<BufReader<tokio::net::tcp::OwnedReadHalf>>,
    ) -> Value {
        let line = tokio::time::timeout(Duration::from_secs(2), lines.next_line())
            .await
            .expect("timed out waiting for broker reply")
            .unwrap()
            .expect("broker closed connection");
        serde_json::from_str(&line).unwrap()
    }

    #[tokio::test]
    async fn enforces_global_limit_and_foreground_reserve() {
        let broker = Arc::new(CompileSlots::new(2, Some("secret".into())));
        let port = broker.clone().bind("127.0.0.1:0").await.unwrap();
        let (mut lines, mut w) = connect(port, Some("secret")).await;

        // Acquire 2 background leases (fills default limit of 2).
        send(&mut w, json!({"op": "acquire", "lease": 1, "background": true})).await;
        send(&mut w, json!({"op": "acquire", "lease": 2, "background": true})).await;
        assert_eq!(recv(&mut lines).await, json!({"op": "grant", "lease": 1}));
        assert_eq!(recv(&mut lines).await, json!({"op": "grant", "lease": 2}));

        // 3rd background lease blocks.
        send(&mut w, json!({"op": "acquire", "lease": 3, "background": true})).await;
        assert!(tokio::time::timeout(Duration::from_millis(60), lines.next_line()).await.is_err());

        // Set capacity(2, foreground_reserve=1): foreground limit becomes 3, background stays 2.
        send(&mut w, json!({"op": "capacity_set", "id": 1, "count": 2, "foreground_reserve": 1})).await;
        send(&mut w, json!({"op": "acquire", "lease": 4, "background": false})).await;
        assert_eq!(recv(&mut lines).await, json!({"op": "grant", "lease": 4}));

        // Background lease 3 is still blocked while 4 holds the foreground reserve.
        assert!(tokio::time::timeout(Duration::from_millis(60), lines.next_line()).await.is_err());

        // Releasing foreground lease 4 brings active to 2 (still at background_limit=2); releasing 1 frees a background slot.
        send(&mut w, json!({"op": "release", "lease": 4})).await;
        send(&mut w, json!({"op": "release", "lease": 1})).await;
        assert_eq!(recv(&mut lines).await, json!({"op": "grant", "lease": 3}));
    }

    #[tokio::test]
    async fn enforces_fair_share_groups() {
        let broker = Arc::new(CompileSlots::new(4, Some("tok".into())));
        let port = broker.clone().bind("127.0.0.1:0").await.unwrap();
        let (mut lines, mut w) = connect(port, Some("tok")).await;

        send(&mut w, json!({"op": "group_set", "group": "g1", "limit": 1})).await;
        send(&mut w, json!({"op": "group_set", "group": "g2", "limit": 1})).await;

        // g1 takes its 1 slot; second g1 waiter blocks, but g2 behind it is granted immediately.
        send(&mut w, json!({"op": "acquire", "lease": 1, "group": "g1"})).await;
        send(&mut w, json!({"op": "acquire", "lease": 2, "group": "g1"})).await;
        send(&mut w, json!({"op": "acquire", "lease": 3, "group": "g2"})).await;

        assert_eq!(recv(&mut lines).await, json!({"op": "grant", "lease": 1}));
        assert_eq!(recv(&mut lines).await, json!({"op": "grant", "lease": 3}));
        assert!(tokio::time::timeout(Duration::from_millis(60), lines.next_line()).await.is_err());

        // Releasing g1's lease 1 wakes g1's lease 2.
        send(&mut w, json!({"op": "release", "lease": 1})).await;
        assert_eq!(recv(&mut lines).await, json!({"op": "grant", "lease": 2}));
    }

    #[tokio::test]
    async fn cancelling_pending_waiter_does_not_leak_slot() {
        let broker = Arc::new(CompileSlots::new(1, None));
        let port = broker.clone().bind("127.0.0.1:0").await.unwrap();
        let (mut lines, mut w) = connect(port, None).await;

        send(&mut w, json!({"op": "acquire", "lease": 1})).await;
        assert_eq!(recv(&mut lines).await, json!({"op": "grant", "lease": 1}));

        // Lease 2 waits, then cancels via release; lease 3 waits behind it.
        send(&mut w, json!({"op": "acquire", "lease": 2})).await;
        send(&mut w, json!({"op": "acquire", "lease": 3})).await;
        send(&mut w, json!({"op": "release", "lease": 2})).await;

        // Releasing lease 1 should grant lease 3 directly (never lease 2).
        send(&mut w, json!({"op": "release", "lease": 1})).await;
        assert_eq!(recv(&mut lines).await, json!({"op": "grant", "lease": 3}));

        send(&mut w, json!({"op": "release", "lease": 3})).await;
        send(&mut w, json!({"op": "stats", "id": 99})).await;
        let stats = recv(&mut lines).await;
        assert_eq!(stats["active"], 0);
    }

    #[tokio::test]
    async fn client_disconnect_releases_slots_and_wakes_other_client() {
        let broker = Arc::new(CompileSlots::new(1, Some("s".into())));
        let port = broker.clone().bind("127.0.0.1:0").await.unwrap();

        let (mut lines1, mut w1) = connect(port, Some("s")).await;
        let (mut lines2, mut w2) = connect(port, Some("s")).await;

        send(&mut w1, json!({"op": "acquire", "lease": 10, "group": "sweep", "group_limit": 1})).await;
        assert_eq!(recv(&mut lines1).await, json!({"op": "grant", "lease": 10}));

        send(&mut w2, json!({"op": "acquire", "lease": 20, "group": "sweep", "group_limit": 1})).await;
        assert!(tokio::time::timeout(Duration::from_millis(60), lines2.next_line()).await.is_err());

        // Simulate client 1 crashing: drop its socket without releasing.
        drop(w1);
        drop(lines1);

        // Client 2 must be granted immediately.
        assert_eq!(recv(&mut lines2).await, json!({"op": "grant", "lease": 20}));

        let health = broker.health();
        assert_eq!(health["disconnect_cleanups"], 1);
        assert_eq!(health["active"], 1);

        drop(w2);
        drop(lines2);
        // Give the server task a moment to process EOF on client 2.
        for _ in 0..40 {
            if broker.health()["active"] == 0 {
                break;
            }
            tokio::time::sleep(Duration::from_millis(10)).await;
        }
        assert_eq!(broker.health()["active"], 0);
    }

    #[tokio::test]
    async fn rejects_unauthorized_connection() {
        let broker = Arc::new(CompileSlots::new(2, Some("right-secret".into())));
        let port = broker.clone().bind("127.0.0.1:0").await.unwrap();
        let stream = TcpStream::connect(("127.0.0.1", port)).await.unwrap();
        let (r, mut w) = stream.into_split();
        let mut lines = BufReader::new(r).lines();

        w.write_all(b"{\"op\":\"auth\",\"token\":\"wrong-secret\"}\n").await.unwrap();
        w.flush().await.unwrap();
        let reply: Value = serde_json::from_str(&lines.next_line().await.unwrap().unwrap()).unwrap();
        assert_eq!(reply["op"], "error");
        assert!(lines.next_line().await.unwrap().is_none());
    }
}
