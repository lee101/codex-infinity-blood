use codex_http_client::{
    DestinationPolicy, HttpClientFactory, NetworkPolicyController, OutboundProxyPolicy,
};
use codex_websocket_client::{WebSocketConnector, WebSocketTlsMode, network_policy_denial};
use futures::{SinkExt, StreamExt};
use std::time::Duration;
use tokio_tungstenite::tungstenite::{
    Error, Message, client::IntoClientRequest, protocol::WebSocketConfig,
};

#[tokio::main(flavor = "current_thread")]
async fn main() {
    codex_utils_rustls_provider::ensure_rustls_crypto_provider();
    let args: Vec<_> = std::env::args().collect();
    let mode = args[1].as_str();
    let controller = NetworkPolicyController::default();
    let policy = controller.policy();
    if mode != "denied" {
        assert!(controller.publish(policy.revision(), DestinationPolicy::Unrestricted));
    }
    let factory = HttpClientFactory::new(OutboundProxyPolicy::RespectSystemProxy)
        .with_network_policy(policy.clone());
    let tls = if mode == "default" {
        WebSocketTlsMode::TungsteniteDefault
    } else {
        WebSocketTlsMode::ExplicitCodexTls
    };
    let connector = WebSocketConnector::new_with_tls_mode(&factory, tls);
    if mode == "invalid-ca" {
        assert!(connector.is_err());
        return;
    }
    let connector = connector.unwrap().with_tcp_nodelay();
    let mut request = args[2].as_str().into_client_request().unwrap();
    request
        .headers_mut()
        .insert("X-Test", "ok".parse().unwrap());
    let mut config = WebSocketConfig::default();
    if mode == "limit" {
        config.max_message_size = Some(8);
    }
    let answer = if matches!(mode, "local" | "local-denied") {
        connector.connect_loopback_direct(request, config).await
    } else if mode == "timeout" {
        assert!(
            tokio::time::timeout(
                Duration::from_millis(120),
                connector.connect(request, config)
            )
            .await
            .is_err()
        );
        return;
    } else {
        connector.connect(request, config).await
    };
    if let Err(error) = answer {
        match mode {
            "denied" => assert!(network_policy_denial(&error).is_some()),
            "local-denied" => assert!(
                matches!(error, Error::Io(ref e) if e.kind() == std::io::ErrorKind::PermissionDenied)
            ),
            "reject" => assert!(
                matches!(error, Error::Http(ref r) if r.status() == 429 && r.headers()["X-Fixture"] == "rejected")
            ),
            "bad-key" => assert!(matches!(error, Error::Protocol(_))),
            "proxy-denied" => assert!(error.to_string().contains("407")),
            "untrusted" => assert!(matches!(error, Error::Tls(_) | Error::Io(_))),
            _ => panic!("{mode}: {error}"),
        }
        return;
    }
    assert!(!matches!(
        mode,
        "denied" | "local-denied" | "reject" | "bad-key" | "proxy-denied" | "untrusted"
    ));
    let (mut stream, response) = answer.unwrap();
    assert_eq!(response.status(), 101);
    assert_eq!(response.headers()["x-fixture"], "ok");
    if matches!(mode, "revoke" | "blocked") {
        let (mut writer, mut reader) = stream.split();
        if mode == "revoke" {
            policy.invalidate();
            let error = writer.send(Message::text("blocked")).await.unwrap_err();
            assert!(network_policy_denial(&error).is_some());
        } else {
            tokio::spawn(async move {
                tokio::time::sleep(Duration::from_millis(60)).await;
                policy.invalidate();
            });
        }
        let error = tokio::time::timeout(Duration::from_millis(1500), reader.next())
            .await
            .unwrap()
            .unwrap()
            .unwrap_err();
        assert!(network_policy_denial(&error).is_some());
        assert!(reader.next().await.is_none());
        return;
    }
    if mode == "limit" {
        stream.send(Message::text("start")).await.unwrap();
        assert!(matches!(stream.next().await, Some(Err(Error::Capacity(_)))));
        return;
    }
    assert_eq!(stream.next().await.unwrap().unwrap(), Message::text("hi"));
    stream.send(Message::text("hello")).await.unwrap();
    assert_eq!(
        stream.next().await.unwrap().unwrap(),
        Message::Ping(vec![42].into())
    );
    assert_eq!(
        stream.next().await.unwrap().unwrap(),
        Message::text("hello")
    );
    let data = Message::binary(vec![0, 255, 1]);
    stream.send(data.clone()).await.unwrap();
    assert_eq!(stream.next().await.unwrap().unwrap(), data);
    assert!(
        matches!(stream.next().await.unwrap().unwrap(), Message::Close(Some(c)) if u16::from(c.code) == 1000)
    );
    assert!(stream.next().await.is_none());
}
