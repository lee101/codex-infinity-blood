use clap::Parser;
use codex_responses_api_proxy::{Args, run_main};
use serde_json::{Value, json};

fn run(op: &str, data: &str) -> serde_json::Result<Value> {
    let argv: Vec<String> = serde_json::from_str(data)?;
    Ok(match op {
        "parse_args" => match Args::try_parse_from(&argv) {
            Ok(a) => json!({
                "ok": true,
                "port": a.port,
                "server_info": a.server_info.map(|p| p.to_string_lossy().into_owned()),
                "http_shutdown": a.http_shutdown,
                "upstream_url": a.upstream_url,
                "dump_dir": a.dump_dir.map(|p| p.to_string_lossy().into_owned()),
                "github_oidc": a.github_oidc,
                "oidc_audience": a.oidc_audience,
                "identity_provider_id": a.identity_provider_id,
                "service_account_id": a.service_account_id,
                "github_oidc_request_url": a.github_oidc_request_url,
            }),
            Err(_) => json!({"ok": false}),
        },
        "preflight_oidc" => {
            let Ok(a) = Args::try_parse_from(&argv) else {
                return Ok(json!({"status": "parse_err"}));
            };
            match run_main(a) {
                Ok(()) => json!({"status": "ok"}),
                Err(err) => {
                    let msg = err.to_string();
                    json!({
                        "status": "rejected",
                        "message": msg,
                        "leaked_sensitive": msg.contains("sensitive"),
                    })
                }
            }
        }
        _ => panic!("unknown operation: {op}"),
    })
}

fn main() {
    let raw_args: Vec<String> = std::env::args().collect();
    if raw_args.len() >= 2 && raw_args[1] == "--serve" {
        let mut proxy_argv = vec!["responses-api-proxy".to_string()];
        proxy_argv.extend_from_slice(&raw_args[2..]);
        let args = Args::parse_from(proxy_argv);
        if let Err(err) = run_main(args) {
            eprintln!("{err:#}");
            std::process::exit(2);
        }
        return;
    }
    for line in std::io::stdin().lines() {
        let line = line.unwrap();
        let (op, data) = line.split_once(' ').unwrap();
        match run(op, data) {
            Ok(value) => println!("{value}"),
            Err(_) => println!("!"),
        }
    }
}
