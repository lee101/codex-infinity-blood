use clap::Parser;
use codex_tcp_tunnel::{Args, run_ssh_proxy, run_ssh_proxy_from_file};
use serde_json::{Value, json};

#[derive(Parser)]
struct Cli {
    #[command(flatten)]
    args: Args,
}

fn run(op: &str, data: &str) -> serde_json::Result<Value> {
    let argv: Vec<String> = serde_json::from_str(data)?;
    Ok(match op {
        "parse_args" => match Cli::try_parse_from(&argv) {
            Ok(cli) => json!({
                "ok": true,
                "proxy_url": cli.args.proxy_url.as_str(),
                "token_file": cli.args.token_file.map(|p| p.to_string_lossy().into_owned()),
            }),
            Err(_) => json!({"ok": false}),
        },
        "validate_route" => {
            let Ok(cli) = Cli::try_parse_from(&argv) else {
                return Ok(json!({"status": "parse_err"}));
            };
            let rt = tokio::runtime::Builder::new_current_thread()
                .enable_all()
                .build()
                .unwrap();
            let mut stdout = Vec::new();
            let res = rt.block_on(run_ssh_proxy(
                cli.args,
                async { Err(anyhow::anyhow!("REACHED_TOKEN")) },
                &mut stdout,
            ));
            match res {
                Ok(()) => json!({"status": "ok"}),
                Err(err) => json!({
                    "status": "rejected",
                    "message": err.to_string(),
                    "stdout_empty": stdout.is_empty(),
                }),
            }
        }
        "token_file_missing" => {
            let Ok(cli) = Cli::try_parse_from(&argv) else {
                return Ok(json!({"status": "parse_err"}));
            };
            let rt = tokio::runtime::Builder::new_current_thread()
                .enable_all()
                .build()
                .unwrap();
            let mut stdout = Vec::new();
            match rt.block_on(run_ssh_proxy_from_file(cli.args, &mut stdout)) {
                Ok(()) => json!({"status": "ok"}),
                Err(err) => json!({
                    "status": "rejected",
                    "message": err.to_string(),
                }),
            }
        }
        _ => panic!("unknown operation: {op}"),
    })
}

fn main() {
    for line in std::io::stdin().lines() {
        let line = line.unwrap();
        let (op, data) = line.split_once(' ').unwrap();
        match run(op, data) {
            Ok(value) => println!("{value}"),
            Err(_) => println!("!"),
        }
    }
}
