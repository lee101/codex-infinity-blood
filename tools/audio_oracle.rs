use codex_protocol::models::AudioReference;
use codex_protocol::models::ResponseItem;
use codex_utils_audio::*;
use serde_json::{Value, json};
use std::time::Duration;

fn run(op: &str, data: &str) -> serde_json::Result<Value> {
    Ok(match op {
        "file_tokens" => {
            let input: Option<(u64, u32)> = serde_json::from_str(data)?;
            let dur = input.map(|(s, n)| Duration::new(s, n));
            json!(estimate_file_audio_tokens(dur))
        }
        "data_url" => {
            let (mime, bytes): (String, Vec<u8>) = serde_json::from_str(data)?;
            json!(audio_data_url(&mime, &bytes))
        }
        "wav_duration" => {
            let bytes: Vec<u8> = serde_json::from_str(data)?;
            json!(wav_duration_seconds(&bytes).map(|v| format!("{v:.6}")))
        }
        "decode" => {
            let url: String = serde_json::from_str(data)?;
            match decode_audio(&url) {
                Ok((mime, bytes)) => json!(["ok", mime, bytes]),
                Err(err) => json!(["err", err.placeholder(), err.to_string()]),
            }
        }
        "decode_strict" => {
            let url: String = serde_json::from_str(data)?;
            let (mime, bytes) = decode_audio(&url).map_err(|e| {
                serde_json::Error::io(std::io::Error::new(
                    std::io::ErrorKind::InvalidData,
                    e.to_string(),
                ))
            })?;
            json!([mime, bytes.len()])
        }
        "prepare_inline" => {
            let mut url: String = serde_json::from_str(data)?;
            match prepare_inline_audio(&mut url) {
                Ok(p) => {
                    let tokens = p.token_count(&url);
                    json!(["ok", url, p.mime, p.bytes.len(), tokens])
                }
                Err(err) => json!(["err", err.placeholder()]),
            }
        }
        "estimates" => {
            let url: String = serde_json::from_str(data)?;
            let audio = AudioReference::Inline {
                audio_url: url.clone(),
            };
            json!([
                audio_sample_count(&url),
                cached_audio_sample_count(&url),
                estimate_inline_audio_context_tokens(&url),
                estimate_tool_audio_tokens(&audio),
                estimate_tool_audio_tokens_without_cache(&audio),
                estimate_tool_audio_tokens(&AudioReference::File {
                    file_id: "file_1".into(),
                }),
            ])
        }
        "prepare_items" => {
            let mut items: Vec<ResponseItem> = serde_json::from_str(data)?;
            prepare_response_items(&mut items);
            serde_json::to_value(&items)?
        }
        _ => panic!("unknown operation"),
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
