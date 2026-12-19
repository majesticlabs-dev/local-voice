use super::ServiceRuntime;
use std::fs;
use std::io::{Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::os::unix::fs::PermissionsExt;
use std::process::Command;
use std::thread;
use std::time::{Duration, Instant};
use tauri::{AppHandle, Manager};

const UNIT: &str = "local-voice.service";

fn unit_active() -> Result<bool, String> {
    let result = Command::new("systemctl")
        .args(["--user", "is-active", "--quiet", UNIT])
        .status()
        .map_err(|e| format!("Cannot query the user service: {e}"))?;
    Ok(result.success())
}

fn probe(port: u16) -> bool {
    let address = SocketAddr::from(([127, 0, 0, 1], port));
    let Ok(mut stream) = TcpStream::connect_timeout(&address, Duration::from_millis(250)) else {
        return false;
    };
    let _ = stream.set_read_timeout(Some(Duration::from_millis(500)));
    if stream
        .write_all(b"GET /health HTTP/1.0\r\nHost: 127.0.0.1\r\n\r\n")
        .is_err()
    {
        return false;
    }
    let mut buffer = [0; 64];
    let mut filled = 0;
    while filled < buffer.len() {
        match stream.read(&mut buffer[filled..]) {
            Ok(0) => break,
            Ok(n) => {
                filled += n;
                if buffer[..filled].contains(&b'\n') { break; }
            }
            Err(_) => break,
        }
    }
    buffer[..filled].starts_with(b"HTTP/1.1 200") || buffer[..filled].starts_with(b"HTTP/1.0 200")
}

fn port_occupied(port: u16) -> bool {
    TcpStream::connect_timeout(
        &SocketAddr::from(([127, 0, 0, 1], port)),
        Duration::from_millis(250),
    )
    .is_ok()
}

pub(super) fn refresh(runtime: &mut ServiceRuntime, port: u16) -> Result<(), String> {
    runtime.last_error = if unit_active()? {
        if probe(port) {
            None
        } else {
            Some(format!(
                "{UNIT} is active but /health is not ready. Check journalctl --user -u {UNIT}."
            ))
        }
    } else if port_occupied(port) {
        Some(format!("Port {port} is occupied by a standalone or other service. Stop it yourself before starting {UNIT}; Local Voice will not kill it."))
    } else {
        Some(format!(
            "{UNIT} is stopped. Check journalctl --user -u {UNIT}."
        ))
    };
    Ok(())
}

pub(super) fn start(port: u16, runtime: &mut ServiceRuntime) -> Result<(), String> {
    if !unit_active()? {
        if port_occupied(port) {
            return Err(format!("Port {port} is occupied by a standalone or other service. Stop it yourself; Local Voice will not kill it."));
        }
        let output = Command::new("systemctl")
            .args(["--user", "start", UNIT])
            .output()
            .map_err(|e| format!("Cannot start {UNIT}: {e}"))?;
        if !output.status.success() {
            return Err(format!(
                "Cannot start {UNIT}: {}. Check journalctl --user -u {UNIT}.",
                String::from_utf8_lossy(&output.stderr).trim()
            ));
        }
    }
    let deadline = Instant::now() + Duration::from_secs(10);
    loop {
        refresh(runtime, port)?;
        if runtime.last_error.is_none() {
            return Ok(());
        }
        if Instant::now() >= deadline || !unit_active()? {
            return Err(runtime.last_error.clone().unwrap_or_default());
        }
        thread::sleep(Duration::from_millis(200));
    }
}

pub(super) fn management_token(app: &AppHandle) -> Result<String, String> {
    let path = app
        .path()
        .app_data_dir()
        .map_err(|e| e.to_string())?
        .join("management-token");
    let metadata = fs::symlink_metadata(&path)
        .map_err(|e| format!("Shared service token unavailable: {e}"))?;
    if !metadata.file_type().is_file() || metadata.permissions().mode() & 0o077 != 0 {
        return Err("Shared service token is not a private regular file".into());
    }
    fs::read_to_string(&path).map_err(|e| e.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::net::TcpListener;

    #[test]
    fn port_probe_accepts_split_status_line() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let server = std::thread::spawn(move || {
            let (mut client, _) = listener.accept().unwrap();
            let mut request = [0; 128];
            client.read(&mut request).unwrap();
            client.write_all(b"HTTP/1.").unwrap();
            std::thread::sleep(Duration::from_millis(30));
            client.write_all(b"1 200 OK\r\n\r\n").unwrap();
        });
        assert!(probe(port));
        server.join().unwrap();
    }

    #[test]
    fn port_probe_does_not_accept_an_unrelated_listener() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        assert!(port_occupied(port));
        assert!(!probe(port));
    }
}
