//! Times a TCP connect to one host. The tests' example of a finished app.

mod report;

use std::net::{SocketAddr, TcpStream, ToSocketAddrs};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

/// Settings come from the environment because that is the one channel
/// every software module runtime gives an app at install.
fn env(name: &str) -> Option<String> {
    std::env::var(name).ok().filter(|v| !v.is_empty())
}

fn number<T: std::str::FromStr + PartialOrd + Default>(name: &str, default: T) -> T {
    let Some(value) = env(name) else {
        return default;
    };
    match value.parse() {
        Ok(n) if n > T::default() => n,
        _ => {
            eprintln!("{name}: {value} is not a whole number above 0, or is too large");
            std::process::exit(2);
        }
    }
}

fn connect(host: &str, port: u16) -> Result<u64, String> {
    let address: SocketAddr = (host, port)
        .to_socket_addrs()
        .map_err(|e| e.to_string())?
        .next()
        .ok_or("the host has no address")?;
    let start = Instant::now();
    TcpStream::connect_timeout(&address, Duration::from_secs(2)).map_err(|e| e.to_string())?;
    Ok(start.elapsed().as_micros() as u64)
}

fn line(time: u64, result: &Result<u64, String>) -> String {
    let (connect, error) = match result {
        Ok(us) => (us.to_string(), "null".to_string()),
        Err(e) => (
            "null".to_string(),
            format!("\"{}\"", e.replace(['"', '\\'], "'")),
        ),
    };
    format!(
        r#"{{"app":"connect-time","version":"{}","time":{time},"connect_us":{connect},"error":{error}}}"#,
        env!("CARGO_PKG_VERSION")
    )
}

fn main() {
    usp::stop::exit_on_signal();
    let once = std::env::args().any(|a| a == "--once");
    let interval = number("CONNECT_TIME_INTERVAL_SECONDS", 60);
    let host = env("CONNECT_TIME_HOST").unwrap_or_else(|| "192.0.2.1".to_string());
    let port = number("CONNECT_TIME_PORT", 80);
    let collector = env("CONNECT_TIME_COLLECTOR_URL").map(|u| {
        report::Url::parse(&u).unwrap_or_else(|e| {
            eprintln!("CONNECT_TIME_COLLECTOR_URL: {e}");
            std::process::exit(2);
        })
    });
    loop {
        let time = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_secs())
            .unwrap_or(0);
        let line = line(time, &connect(&host, port));
        println!("{line}");
        if let Some(url) = &collector {
            if let Err(e) = report::post(url, &line, Duration::from_secs(2)) {
                eprintln!("connect-time: collector: {e}");
            }
        }
        if once {
            return;
        }
        std::thread::sleep(Duration::from_secs(interval));
    }
}

#[cfg(test)]
mod tests {
    #[test]
    fn a_failure_is_null_and_says_why() {
        let line = super::line(1, &Err("refused \"x\"".to_string()));
        assert!(line.ends_with(r#""connect_us":null,"error":"refused 'x'"}"#));
    }
}
