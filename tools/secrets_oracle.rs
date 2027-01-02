use std::collections::HashMap;
use std::io::{self, BufRead, Write};
use std::path::PathBuf;
use std::sync::{Arc, Mutex};

use codex_keyring_store::{CredentialStoreError, KeyringStore};
use codex_secrets::{
    LocalSecretsBackend, LocalSecretsNamespace, SecretName, SecretScope, SecretsBackendKind,
    SecretsManager, compute_keyring_account, environment_id_from_cwd, local_failure,
    redact_command_history, redact_secrets,
};
use serde_json::{Value, json};

#[derive(Default, Debug)]
struct MemKeyring {
    data: Mutex<HashMap<(String, String), String>>,
}

impl KeyringStore for MemKeyring {
    fn load(&self, service: &str, key: &str) -> Result<Option<String>, CredentialStoreError> {
        Ok(self
            .data
            .lock()
            .unwrap()
            .get(&(service.to_string(), key.to_string()))
            .cloned())
    }

    fn save(&self, service: &str, key: &str, value: &str) -> Result<(), CredentialStoreError> {
        self.data
            .lock()
            .unwrap()
            .insert((service.to_string(), key.to_string()), value.to_string());
        Ok(())
    }

    fn delete(&self, service: &str, key: &str) -> Result<bool, CredentialStoreError> {
        Ok(self
            .data
            .lock()
            .unwrap()
            .remove(&(service.to_string(), key.to_string()))
            .is_some())
    }
}

fn parse_ns(s: &str) -> LocalSecretsNamespace {
    match s {
        "managed" => LocalSecretsNamespace::ManagedSecrets,
        "codex_auth" => LocalSecretsNamespace::CodexAuth,
        "mcp_oauth" => LocalSecretsNamespace::McpOAuth,
        "gateway_oauth" => LocalSecretsNamespace::GatewayOAuth,
        other => panic!("unknown ns {other}"),
    }
}

fn failure_json(err: &anyhow::Error) -> Value {
    match local_failure(err) {
        Some((stage, reason)) => json!({ "stage": stage, "reason": reason }),
        None => Value::Null,
    }
}

fn handle(op: &str, data: &Value) -> Value {
    match op {
        "secret_name" => {
            let raw = data["raw"].as_str().unwrap();
            match SecretName::new(raw) {
                Ok(n) => json!({
                    "ok": true,
                    "asStr": n.as_str(),
                    "globalKey": SecretScope::Global.canonical_key(&n),
                }),
                Err(_) => json!({ "ok": false }),
            }
        }
        "secret_scope" => {
            let env_id = data["env_id"].as_str().unwrap();
            let name = SecretName::new("API_KEY").unwrap();
            match SecretScope::environment(env_id) {
                Ok(scope) => json!({ "ok": true, "key": scope.canonical_key(&name) }),
                Err(_) => json!({ "ok": false }),
            }
        }
        "env_id" => {
            let cwd = PathBuf::from(data["cwd"].as_str().unwrap());
            json!({ "id": environment_id_from_cwd(&cwd) })
        }
        "keyring_account" => {
            let home = PathBuf::from(data["home"].as_str().unwrap());
            let ns = parse_ns(data["ns"].as_str().unwrap());
            json!({ "account": compute_keyring_account(&home, ns) })
        }
        "redact_secrets" => {
            let input = data["text"].as_str().unwrap().to_string();
            json!({ "out": redact_secrets(input) })
        }
        "redact_cmd" => {
            let input = data["text"].as_str().unwrap();
            json!({ "out": redact_command_history(input) })
        }
        "local_roundtrip" => {
            let home = PathBuf::from(data["home"].as_str().unwrap());
            let ns = parse_ns(data["ns"].as_str().unwrap());
            let keyring = Arc::new(MemKeyring::default());
            let mgr = SecretsManager::new_with_keyring_store_and_namespace(
                home.clone(),
                SecretsBackendKind::Local,
                keyring.clone(),
                ns,
            );
            let n1 = SecretName::new("GITHUB_TOKEN").unwrap();
            let n2 = SecretName::new("OPENAI_KEY").unwrap();
            let s_global = SecretScope::Global;
            let s_env = SecretScope::environment("proj-1").unwrap();

            let set_empty = mgr.set(&s_global, &n1, "").is_ok();
            mgr.set(&s_global, &n1, "tok-global").unwrap();
            mgr.set(&s_env, &n2, "tok-env").unwrap();
            let g1 = mgr.get(&s_global, &n1).unwrap();
            let g2 = mgr.get(&s_env, &n2).unwrap();
            let list_all: Vec<String> = mgr
                .list(None)
                .unwrap()
                .into_iter()
                .map(|e| e.scope.canonical_key(&e.name))
                .collect();
            let list_env: Vec<String> = mgr
                .list(Some(&s_env))
                .unwrap()
                .into_iter()
                .map(|e| e.scope.canonical_key(&e.name))
                .collect();
            let del1 = mgr.delete(&s_global, &n1).unwrap();
            let del1_again = mgr.delete(&s_global, &n1).unwrap();
            let g1_after = mgr.get(&s_global, &n1).unwrap();

            // Test error stages
            let acct = compute_keyring_account(&home, ns);
            let orig_key = keyring.load("codex", &acct).unwrap().unwrap();
            keyring.delete("codex", &acct).unwrap();
            let missing_fail = failure_json(&mgr.get(&s_env, &n2).unwrap_err());
            keyring.save("codex", &acct, "wrong-passphrase-12345").unwrap();
            let wrong_fail = failure_json(&mgr.get(&s_env, &n2).unwrap_err());
            keyring.save("codex", &acct, &orig_key).unwrap();
            let recovered = mgr.get(&s_env, &n2).unwrap();

            // Test invalid ciphertext failure label
            let filename = match ns {
                LocalSecretsNamespace::ManagedSecrets => "local.age",
                LocalSecretsNamespace::CodexAuth => "codex_auth.age",
                LocalSecretsNamespace::McpOAuth => "mcp_oauth.age",
                LocalSecretsNamespace::GatewayOAuth => "gateway_oauth.age",
            };
            let path = home.join("secrets").join(filename);
            std::fs::write(&path, b"not-valid-age").unwrap();
            let corrupt_fail = failure_json(&mgr.get(&s_env, &n2).unwrap_err());
            let _ = std::fs::remove_file(&path);

            json!({
                "setEmpty": set_empty,
                "g1": g1,
                "g2": g2,
                "listAll": list_all,
                "listEnv": list_env,
                "del1": del1,
                "del1Again": del1_again,
                "g1After": g1_after,
                "missingFail": missing_fail,
                "wrongFail": wrong_fail,
                "recovered": recovered,
                "corruptFail": corrupt_fail,
            })
        }
        "interop_write" => {
            // Write an age-encrypted secrets file with a fixed passphrase so the other runtime can decrypt it.
            let home = PathBuf::from(data["home"].as_str().unwrap());
            let passphrase = data["passphrase"].as_str().unwrap();
            let value = data["value"].as_str().unwrap();
            let keyring = Arc::new(MemKeyring::default());
            let acct = compute_keyring_account(&home, LocalSecretsNamespace::ManagedSecrets);
            keyring.save("codex", &acct, passphrase).unwrap();
            let backend = LocalSecretsBackend::new(home, keyring);
            let name = SecretName::new("INTEROP_KEY").unwrap();
            backend.set(&SecretScope::Global, &name, value).unwrap();
            json!({ "ok": true })
        }
        "interop_read" => {
            // Decrypt an age-encrypted secrets file written by the other runtime.
            let home = PathBuf::from(data["home"].as_str().unwrap());
            let passphrase = data["passphrase"].as_str().unwrap();
            let keyring = Arc::new(MemKeyring::default());
            let acct = compute_keyring_account(&home, LocalSecretsNamespace::ManagedSecrets);
            keyring.save("codex", &acct, passphrase).unwrap();
            let backend = LocalSecretsBackend::new(home, keyring);
            let name = SecretName::new("INTEROP_KEY").unwrap();
            let val = backend.get(&SecretScope::Global, &name).unwrap();
            json!({ "value": val })
        }
        other => panic!("unknown op {other}"),
    }
}

fn main() {
    let stdin = io::stdin();
    let mut stdout = io::BufWriter::new(io::stdout().lock());
    for line in stdin.lock().lines() {
        let line = line.unwrap();
        let line = line.trim();
        if line.is_empty() {
            continue;
        }
        let (op, rest) = line.split_once(' ').unwrap();
        let data: Value = serde_json::from_str(rest).unwrap();
        let out = handle(op, &data);
        writeln!(stdout, "{out}").unwrap();
    }
    stdout.flush().unwrap();
}
