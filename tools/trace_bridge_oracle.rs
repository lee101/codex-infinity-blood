use codex_otel_trace_websocket::TraceWebSocket;
use std::io::Write;
use std::net::{Ipv4Addr, SocketAddr};

#[tokio::main(flavor = "current_thread")]
async fn main() -> anyhow::Result<()> {
    let url = std::env::args().nth(1).expect("expected listen URL");
    if let Some(addr) = url
        .strip_prefix("ws://")
        .and_then(|s| s.parse::<SocketAddr>().ok())
    {
        anyhow::ensure!(addr.ip() == Ipv4Addr::LOCALHOST, "loopback test only");
    }
    let mut bridge = TraceWebSocket::start(&url).await?;
    println!("{}", bridge.exporter_endpoint());
    println!("{}", bridge.listen_addr());
    std::io::stdout().flush()?;

    let (tx, rx) = tokio::sync::oneshot::channel();
    std::thread::spawn(move || {
        let _ = std::io::copy(&mut std::io::stdin().lock(), &mut std::io::sink());
        let _ = tx.send(());
    });
    tokio::select! {
        result = bridge.wait_for_failure() => result,
        _ = rx => Ok(()),
    }
}
