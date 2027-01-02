use codex_agent_identity::*;
use codex_protocol::protocol::SessionSource;
use serde_json::{Value, json};

fn run(op: &str, data: &str) -> serde_json::Result<Value> {
    Ok(match op {
        "env" => {
            let url: String = serde_json::from_str(data)?;
            match ChatGptEnvironment::from_chatgpt_base_url(&url) {
                Ok(env) => {
                    let name = match env {
                        ChatGptEnvironment::Production => "production",
                        ChatGptEnvironment::Staging => "staging",
                    };
                    json!([
                        name,
                        env.chatgpt_base_url(),
                        env.agent_identity_authapi_base_url()
                    ])
                }
                Err(_) => json!("err"),
            }
        }
        "urls" => {
            let (authapi_base, runtime_id, jwt_base): (String, String, String) =
                serde_json::from_str(data)?;
            json!([
                agent_registration_url(&authapi_base),
                agent_task_registration_url(&authapi_base, &runtime_id),
                agent_identity_jwks_url(&jwt_base),
            ])
        }
        "key_ops" => {
            let (pkcs8_b64, runtime_id, timestamp): (String, String, String) =
                serde_json::from_str(data)?;
            let key = AgentIdentityKey {
                agent_runtime_id: &runtime_id,
                private_key_pkcs8_base64: &pkcs8_b64,
            };
            let res = (|| -> anyhow::Result<Value> {
                let ssh = public_key_ssh_from_private_key_pkcs8_base64(&pkcs8_b64)?;
                let vk = verifying_key_from_private_key_pkcs8_base64(&pkcs8_b64)?;
                let c25519 = curve25519_secret_key_from_private_key_pkcs8_base64(&pkcs8_b64)?;
                let sig = sign_task_registration_payload(key, &timestamp)?;
                Ok(json!([
                    ssh,
                    vk.as_bytes().to_vec(),
                    c25519.to_bytes().to_vec(),
                    sig,
                ]))
            })();
            match res {
                Ok(v) => v,
                Err(_) => json!("err"),
            }
        }
        "unseal" => {
            let (pkcs8_b64, encrypted_b64): (String, String) = serde_json::from_str(data)?;
            let key = AgentIdentityKey {
                agent_runtime_id: "agent-parity",
                private_key_pkcs8_base64: &pkcs8_b64,
            };
            match decrypt_task_id_response(key, &encrypted_b64) {
                Ok(plain) => json!(["ok", plain]),
                Err(_) => json!("err"),
            }
        }
        "decode_jwt" => {
            let (jwt, jwks_val): (String, Option<Value>) = serde_json::from_str(data)?;
            let jwks: Option<jsonwebtoken::jwk::JwkSet> = match jwks_val {
                Some(v) => Some(serde_json::from_value(v).unwrap()),
                None => None,
            };
            match decode_agent_identity_jwt(&jwt, jwks.as_ref()) {
                Ok(c) => json!([
                    "ok",
                    {
                        "iss": c.iss,
                        "aud": c.aud,
                        "iat": c.iat,
                        "exp": c.exp,
                        "agent_runtime_id": c.agent_runtime_id,
                        "agent_private_key": c.agent_private_key,
                        "account_id": c.account_id,
                        "chatgpt_user_id": c.chatgpt_user_id,
                        "email": c.email,
                        "plan_type": c.plan_type,
                        "chatgpt_account_is_fedramp": c.chatgpt_account_is_fedramp,
                    }
                ]),
                Err(_) => json!("err"),
            }
        }
        "abom" => {
            let source: SessionSource = serde_json::from_str(data)?;
            let abom = build_abom(source);
            serde_json::to_value(abom)?
        }
        "retryable" => {
            let status: u16 = serde_json::from_str(data)?;
            let code = http::StatusCode::from_u16(status).unwrap();
            let err = anyhow::Error::msg(format!("status {code}"));
            let _ = err;
            json!(code == http::StatusCode::TOO_MANY_REQUESTS || code.is_server_error())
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
