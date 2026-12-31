use codex_http_client::{HttpClientFactory, OutboundProxyPolicy};
use codex_lmstudio::{DEFAULT_OSS_MODEL, LMStudioClient, ensure_oss_ready};
use std::io;

#[tokio::main(flavor = "current_thread")]
async fn main() {
    let args: Vec<String> = std::env::args().collect();
    let result = run(&args[1], &args[2], args.get(3).map(String::as_str)).await;
    println!("{}", result.unwrap_or_else(|e| e.to_string()));
}

async fn run(mode: &str, base: &str, model: Option<&str>) -> io::Result<String> {
    let factory = HttpClientFactory::new(OutboundProxyPolicy::ReqwestDefault);
    if mode == "ensure" {
        ensure_oss_ready(model, base, factory).await?;
        // Keep the runtime alive until the loopback fixture has seen the detached POST.
        tokio::time::timeout(std::time::Duration::from_secs(5), async {
            while !std::path::Path::new("post.seen").exists() {
                tokio::time::sleep(std::time::Duration::from_millis(5)).await;
            }
        })
        .await
        .expect("no background load request");
    } else {
        let client = LMStudioClient::connect(base, factory).await?;
        let name = model.unwrap_or(DEFAULT_OSS_MODEL);
        match mode {
            "fetch" => return Ok(serde_json::to_string(&client.fetch_models().await?)?),
            "load" => client.load_model(name).await?,
            "download" => client.download_model(name).await?,
            _ => panic!("unknown mode"),
        }
    }
    Ok("ok".to_owned())
}
