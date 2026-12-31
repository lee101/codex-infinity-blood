use codex_http_client::{HttpClientFactory, OutboundProxyPolicy};
use codex_ollama::{
    DEFAULT_OSS_MODEL, OllamaClient, PullEvent, ensure_oss_ready, ensure_responses_supported,
};
use futures::StreamExt;
use std::io;

#[tokio::main(flavor = "current_thread")]
async fn main() {
    let args: Vec<String> = std::env::args().collect();
    let result = run(&args[1], &args[2], args.get(3).map(String::as_str)).await;
    println!("{}", result.unwrap_or_else(|e| e.to_string()));
}

async fn run(mode: &str, base: &str, model: Option<&str>) -> io::Result<String> {
    let factory = HttpClientFactory::new(OutboundProxyPolicy::ReqwestDefault);
    let client = OllamaClient::connect(base, factory).await?;
    match mode {
        "ensure" => ensure_oss_ready(model, &client).await?,
        "supported" => ensure_responses_supported(&client).await?,
        "version" => {
            return Ok(client
                .fetch_version()
                .await?
                .map(|v| v.to_string())
                .unwrap_or_default());
        }
        "fetch" => return Ok(serde_json::to_string(&client.fetch_models().await?)?),
        "pull" => {
            let mut stream = client
                .pull_model_stream(model.unwrap_or(DEFAULT_OSS_MODEL))
                .await?;
            let mut events = Vec::new();
            while let Some(event) = stream.next().await {
                events.push(match event {
                    PullEvent::Success => "success".to_owned(),
                    PullEvent::Status(status) => format!("status:{status}"),
                    PullEvent::Error(error) => format!("error:{error}"),
                    PullEvent::ChunkProgress {
                        digest,
                        total,
                        completed,
                    } => {
                        let total = total.map(|v| v.to_string()).unwrap_or_default();
                        let completed = completed.map(|v| v.to_string()).unwrap_or_default();
                        format!("progress:{digest}:{total}:{completed}")
                    }
                });
            }
            return Ok(serde_json::to_string(&events)?);
        }
        _ => panic!("unknown mode"),
    }
    Ok("ok".to_owned())
}
