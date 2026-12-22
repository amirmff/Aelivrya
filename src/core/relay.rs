//! HTTP/CONNECT relay for proxy mode.
//!
//! When the VPN client exposes only a local proxy (no TUN adapter), the hotspot still gives
//! clients a network. Clients point their HTTP proxy at this relay, and the relay **forwards to
//! the upstream proxy** configured in the SOURCE field (the VPN client's local proxy), so their
//! traffic leaves through the tunnel instead of the bare uplink.
//!
//! Deliberately small and dependency-free: a thread per connection, straight byte piping, and a
//! stop flag. It is a relay, not a cache or a TLS terminator.

use std::io::{BufRead, BufReader, Read, Write};
use std::net::{TcpListener, TcpStream};
use std::sync::atomic::{AtomicBool, AtomicU32, Ordering};
use std::sync::Arc;
use std::time::Duration;

#[derive(Default)]
pub struct Stats {
    pub connections: AtomicU32,
    pub failed: AtomicU32,
}

pub struct Relay {
    port: u16,
    stop: Arc<AtomicBool>,
    stats: Arc<Stats>,
    upstream: Arc<(String, u16)>,
    thread: Option<std::thread::JoinHandle<()>>,
}

impl Relay {
    /// Bind `0.0.0.0:listen_port` and forward everything to `upstream_host:upstream_port`.
    /// Returns once the socket is listening, so a bind failure is reported to the caller.
    pub fn start(
        listen_port: u16,
        upstream_host: &str,
        upstream_port: u16,
    ) -> Result<Self, String> {
        let listener = TcpListener::bind(("0.0.0.0", listen_port))
            .map_err(|e| format!("cannot listen on port {listen_port}: {e}"))?;
        // Port 0 asks the OS for an ephemeral port; report the one actually bound.
        let bound = listener
            .local_addr()
            .map_err(|e| format!("socket address: {e}"))?
            .port();
        listener
            .set_nonblocking(true)
            .map_err(|e| format!("socket setup: {e}"))?;

        let upstream_host = upstream_host.trim();
        let upstream_host = if upstream_host.is_empty() {
            "127.0.0.1".to_string()
        } else {
            upstream_host.to_string()
        };
        let upstream = Arc::new((upstream_host, upstream_port));

        let stop = Arc::new(AtomicBool::new(false));
        let stats = Arc::new(Stats::default());
        let thread_stop = Arc::clone(&stop);
        let thread_stats = Arc::clone(&stats);
        let thread_upstream = Arc::clone(&upstream);

        let thread = std::thread::spawn(move || {
            while !thread_stop.load(Ordering::Relaxed) {
                match listener.accept() {
                    Ok((stream, _peer)) => {
                        thread_stats.connections.fetch_add(1, Ordering::Relaxed);
                        let stats = Arc::clone(&thread_stats);
                        let upstream = Arc::clone(&thread_upstream);
                        std::thread::spawn(move || {
                            if handle(stream, &upstream.0, upstream.1).is_err() {
                                stats.failed.fetch_add(1, Ordering::Relaxed);
                            }
                        });
                    }
                    Err(ref error) if error.kind() == std::io::ErrorKind::WouldBlock => {
                        std::thread::sleep(Duration::from_millis(25));
                    }
                    Err(_) => break,
                }
            }
        });

        Ok(Self {
            port: bound,
            stop,
            stats,
            upstream,
            thread: Some(thread),
        })
    }

    pub fn port(&self) -> u16 {
        self.port
    }

    /// `host:port` of the proxy this relay forwards to.
    pub fn upstream(&self) -> String {
        format!("{}:{}", self.upstream.0, self.upstream.1)
    }

    pub fn connections(&self) -> u32 {
        self.stats.connections.load(Ordering::Relaxed)
    }

    pub fn failed(&self) -> u32 {
        self.stats.failed.load(Ordering::Relaxed)
    }

    pub fn stop(&mut self) {
        self.stop.store(true, Ordering::Relaxed);
        if let Some(thread) = self.thread.take() {
            let _ = thread.join();
        }
    }
}

impl Drop for Relay {
    fn drop(&mut self) {
        self.stop();
    }
}

fn bad_gateway(client: &mut TcpStream, detail: &str) {
    let body = format!("Aelivrya relay could not reach the upstream proxy ({detail}).");
    let _ = write!(
        client,
        "HTTP/1.1 502 Bad Gateway\r\nContent-Type: text/plain\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
        body.len(),
        body
    );
}

fn handle(mut client: TcpStream, upstream_host: &str, upstream_port: u16) -> std::io::Result<()> {
    // On Windows an accepted socket inherits the listener's non-blocking mode. The listener is
    // non-blocking so the accept loop can check the stop flag, so the connection must opt back
    // into blocking — otherwise reads fail with WSAEWOULDBLOCK the moment no data is queued yet.
    client.set_nonblocking(false)?;
    client.set_read_timeout(Some(Duration::from_secs(30)))?;
    let mut reader = BufReader::new(client.try_clone()?);

    let mut request_line = String::new();
    reader.read_line(&mut request_line)?;
    if request_line.is_empty() {
        return Ok(());
    }

    let mut parts = request_line.split_whitespace();
    let method = parts.next().unwrap_or_default().to_string();
    let target = parts.next().unwrap_or_default().to_string();
    let version = parts.next().unwrap_or("HTTP/1.1").to_string();

    // Drain the header block.
    let mut headers = Vec::new();
    loop {
        let mut line = String::new();
        if reader.read_line(&mut line)? == 0 {
            break;
        }
        if line == "\r\n" || line == "\n" {
            break;
        }
        headers.push(line);
    }

    // Tunnels and streaming responses can idle for a long time; no read timeout from here on.
    let _ = client.set_read_timeout(None);

    let mut upstream = match TcpStream::connect((upstream_host, upstream_port)) {
        Ok(stream) => stream,
        Err(error) => {
            bad_gateway(&mut client, &format!("{upstream_host}:{upstream_port} - {error}"));
            return Err(error);
        }
    };

    if method.eq_ignore_ascii_case("CONNECT") {
        tunnel(client, reader, &mut upstream, &target, &headers)?;
        return Ok(());
    }

    // Plain HTTP: the client sends an absolute-form target (GET http://host/path HTTP/1.1).
    // Pass it to the upstream proxy unchanged — that is what makes it leave through the tunnel.
    if !target.to_ascii_lowercase().starts_with("http://") {
        client.write_all(b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\n\r\n")?;
        return Ok(());
    }

    let authority = target
        .strip_prefix("http://")
        .or_else(|| target.strip_prefix("HTTP://"))
        .map(|rest| rest.split('/').next().unwrap_or(rest))
        .unwrap_or("");

    let mut forwarded = format!("{method} {target} {version}\r\n");
    let mut host_seen = false;
    for line in &headers {
        let lower = line.to_ascii_lowercase();
        if lower.starts_with("proxy-connection") || lower.starts_with("connection:") {
            continue;
        }
        if lower.starts_with("host:") {
            host_seen = true;
        }
        forwarded.push_str(line);
    }
    if !host_seen {
        forwarded.push_str(&format!("Host: {authority}\r\n"));
    }
    forwarded.push_str("Connection: close\r\n\r\n");

    upstream.set_write_timeout(Some(Duration::from_secs(30)))?;
    upstream.write_all(forwarded.as_bytes())?;

    // Upload the request body, if any.
    if let Some(length) = content_length(&headers) {
        let mut remaining = length;
        let mut buffer = [0u8; 16 * 1024];
        while remaining > 0 {
            let want = remaining.min(buffer.len());
            let read = reader.read(&mut buffer[..want])?;
            if read == 0 {
                break;
            }
            upstream.write_all(&buffer[..read])?;
            remaining -= read;
        }
    }
    upstream.flush()?;

    // Stream the response back (no buffering the whole body).
    let _ = upstream.set_read_timeout(None);
    let mut buffer = [0u8; 16 * 1024];
    loop {
        let read = upstream.read(&mut buffer)?;
        if read == 0 {
            break;
        }
        client.write_all(&buffer[..read])?;
    }
    Ok(())
}

/// Open a CONNECT tunnel through the upstream proxy and pipe bytes both ways.
fn tunnel(
    mut client: TcpStream,
    client_reader: BufReader<TcpStream>,
    upstream: &mut TcpStream,
    target: &str,
    headers: &[String],
) -> std::io::Result<()> {
    let mut request = format!("CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n");
    for line in headers {
        let lower = line.to_ascii_lowercase();
        if lower.starts_with("proxy-") || lower.starts_with("connection:") || lower.starts_with("host:") {
            continue;
        }
        request.push_str(line);
    }
    request.push_str("\r\n");
    upstream.write_all(request.as_bytes())?;
    upstream.flush()?;
    upstream.set_read_timeout(Some(Duration::from_secs(20)))?;

    let mut upstream_reader = BufReader::new(upstream.try_clone()?);
    let mut status_line = String::new();
    upstream_reader.read_line(&mut status_line)?;
    let mut header_block = status_line.clone();
    loop {
        let mut line = String::new();
        if upstream_reader.read_line(&mut line)? == 0 {
            break;
        }
        if line == "\r\n" || line == "\n" {
            break;
        }
        header_block.push_str(&line);
    }

    let status = status_line.split_whitespace().nth(1).unwrap_or("");
    if status != "200" {
        // Upstream refused the tunnel; hand its response back so the client sees why.
        client.write_all(header_block.as_bytes())?;
        client.write_all(b"\r\n")?;
        return Ok(());
    }

    let _ = upstream.set_read_timeout(None);
    client.write_all(b"HTTP/1.1 200 Connection Established\r\n\r\n")?;
    let upstream_writer = upstream.try_clone()?;
    pipe_both(client, client_reader, upstream_reader, upstream_writer);
    Ok(())
}

fn content_length(headers: &[String]) -> Option<usize> {
    headers.iter().find_map(|line| {
        let lower = line.to_ascii_lowercase();
        lower
            .strip_prefix("content-length:")
            .and_then(|value| value.trim().parse().ok())
    })
}

fn pipe_both(
    client: TcpStream,
    mut client_reader: BufReader<TcpStream>,
    mut upstream_reader: BufReader<TcpStream>,
    mut upstream_writer: TcpStream,
) {
    let mut client_writer = match client.try_clone() {
        Ok(stream) => stream,
        Err(_) => return,
    };

    let up = std::thread::spawn(move || {
        let mut buffer = [0u8; 16 * 1024];
        while let Ok(read) = client_reader.read(&mut buffer) {
            if read == 0 || upstream_writer.write_all(&buffer[..read]).is_err() {
                break;
            }
        }
        // Half-close: tell the upstream this direction is done, but leave the other direction
        // running. `Shutdown::Both` here would tear down a tunnel that is still receiving.
        let _ = upstream_writer.shutdown(std::net::Shutdown::Write);
    });

    let mut buffer = [0u8; 16 * 1024];
    while let Ok(read) = upstream_reader.read(&mut buffer) {
        if read == 0 || client_writer.write_all(&buffer[..read]).is_err() {
            break;
        }
    }
    let _ = client_writer.shutdown(std::net::Shutdown::Write);
    // Do not join here: the client may legitimately keep its direction open after the upstream
    // finished. The thread ends on its own when the client closes.
    let _ = up;
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::{Read as _, Write as _};

    /// A one-shot upstream proxy: records the request line, answers with a known body.
    fn mock_proxy(body: &'static str) -> (u16, std::thread::JoinHandle<String>) {
        let listener = TcpListener::bind(("127.0.0.1", 0)).unwrap();
        let port = listener.local_addr().unwrap().port();
        let handle = std::thread::spawn(move || {
            let (mut stream, _) = listener.accept().unwrap();
            let mut reader = BufReader::new(stream.try_clone().unwrap());
            let mut first = String::new();
            reader.read_line(&mut first).unwrap();
            loop {
                let mut line = String::new();
                if reader.read_line(&mut line).unwrap() == 0 || line == "\r\n" {
                    break;
                }
            }
            let _ = write!(
                stream,
                "HTTP/1.1 200 OK\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
                body.len(),
                body
            );
            first
        });
        (port, handle)
    }

    #[test]
    fn forwards_absolute_form_requests_through_upstream() {
        let (upstream_port, server) = mock_proxy("hello");
        let mut relay = Relay::start(0, "127.0.0.1", upstream_port).unwrap();
        let relay_port = relay.port();

        let mut client = TcpStream::connect(("127.0.0.1", relay_port)).unwrap();
        let request =
            "GET http://example.test/x HTTP/1.1\r\nHost: example.test\r\n\r\n";
        client.write_all(request.as_bytes()).unwrap();
        let mut response = String::new();
        client.read_to_string(&mut response).unwrap();

        assert!(response.starts_with("HTTP/1.1 200"), "got: {response}");
        assert!(response.ends_with("hello"), "got: {response}");
        let seen = server.join().unwrap();
        assert!(
            seen.starts_with("GET http://example.test/x HTTP/1.1"),
            "upstream saw: {seen}"
        );
        assert_eq!(relay.upstream(), format!("127.0.0.1:{upstream_port}"));
        assert_eq!(relay.connections(), 1);
        relay.stop();
    }

    #[test]
    fn tunnels_connect_through_upstream() {
        // Upstream proxy: accepts CONNECT, answers 200, then echoes bytes.
        let listener = TcpListener::bind(("127.0.0.1", 0)).unwrap();
        let upstream_port = listener.local_addr().unwrap().port();
        let upstream = std::thread::spawn(move || {
            let (mut stream, _) = listener.accept().unwrap();
            let mut reader = BufReader::new(stream.try_clone().unwrap());
            let mut first = String::new();
            reader.read_line(&mut first).unwrap();
            loop {
                let mut line = String::new();
                if reader.read_line(&mut line).unwrap() == 0 || line == "\r\n" {
                    break;
                }
            }
            stream
                .write_all(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                .unwrap();
            let mut buffer = [0u8; 64];
            let read = reader.read(&mut buffer).unwrap();
            stream.write_all(&buffer[..read]).unwrap();
            first
        });

        let mut relay = Relay::start(0, "127.0.0.1", upstream_port).unwrap();
        let relay_port = relay.port();

        let mut client = TcpStream::connect(("127.0.0.1", relay_port)).unwrap();
        client
            .write_all(b"CONNECT example.test:443 HTTP/1.1\r\nHost: example.test:443\r\n\r\n")
            .unwrap();
        let mut reader = BufReader::new(client.try_clone().unwrap());
        let mut status = String::new();
        reader.read_line(&mut status).unwrap();
        loop {
            let mut line = String::new();
            if reader.read_line(&mut line).unwrap() == 0 || line == "\r\n" {
                break;
            }
        }
        assert!(status.starts_with("HTTP/1.1 200"), "got: {status}");

        client.write_all(b"ping").unwrap();
        let mut echoed = [0u8; 4];
        reader.read_exact(&mut echoed).unwrap();
        assert_eq!(&echoed, b"ping");

        let seen = upstream.join().unwrap();
        assert!(
            seen.starts_with("CONNECT example.test:443 HTTP/1.1"),
            "upstream saw: {seen}"
        );
        relay.stop();
    }

    #[test]
    fn reports_bad_gateway_when_upstream_is_down() {
        // Port 1 is never an ephemeral port, so another test cannot be handed it while this runs
        // (grabbing a free ephemeral port and releasing it races with the other tests' listeners).
        let mut relay = Relay::start(0, "127.0.0.1", 1).unwrap();
        let relay_port = relay.port();
        let mut client = TcpStream::connect(("127.0.0.1", relay_port)).unwrap();
        client
            .write_all(b"GET http://example.test/ HTTP/1.1\r\nHost: example.test\r\n\r\n")
            .unwrap();
        let mut response = String::new();
        client.read_to_string(&mut response).unwrap();
        assert!(response.starts_with("HTTP/1.1 502"), "got: {response}");
        relay.stop();
    }
}
