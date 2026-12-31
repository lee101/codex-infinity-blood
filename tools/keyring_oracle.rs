use codex_keyring_store::{
    CredentialStoreError, DefaultKeyringStore, KeyringStore, tests::MockKeyringStore,
};
use keyring::credential::{Credential, CredentialApi, CredentialBuilderApi};
use keyring::{Error, mock::MockCredential};
use std::error::Error as _;
use std::io::{self, ErrorKind};
use std::sync::Arc;

// Give the real DefaultKeyringStore a fresh synthetic entry per call. No
// session bus, desktop keyring or kernel credential is used by this oracle.
#[derive(Debug)]
struct Fixture;
impl CredentialBuilderApi for Fixture {
    fn build(
        &self,
        _: Option<&str>,
        service: &str,
        user: &str,
    ) -> keyring::Result<Box<Credential>> {
        if service == "open-error" {
            return Err(error(user));
        }
        let entry = MockCredential::default();
        if user == "present" {
            entry.set_password("sample")?;
        } else if user != "absent" {
            entry.set_error(error(user));
        }
        Ok(Box::new(entry))
    }
    fn as_any(&self) -> &dyn std::any::Any {
        self
    }
}

fn error(name: &str) -> Error {
    match name {
        "missing" => Error::NoEntry,
        "bytes" => Error::BadEncoding(vec![0xff, 0xfe]),
        "empty" => Error::Ambiguous(vec![]),
        "multiple" => Error::Ambiguous(vec![
            Box::new(MockCredential::default()),
            Box::new(MockCredential::default()),
        ]),
        "length" => Error::TooLong("test".into(), 32),
        "invalid" => Error::Invalid("test".into(), "reason".into()),
        "locked" => Error::PlatformFailure(Box::new(secret_service::Error::Locked)),
        "unavailable" => Error::NoStorageAccess(Box::new(secret_service::Error::Unavailable)),
        "other" => {
            Error::NoStorageAccess(Box::new(io::Error::other("locked timeout access denied")))
        }
        "timeout" => Error::PlatformFailure(Box::new(io::Error::new(ErrorKind::TimedOut, "test"))),
        "shared" => Error::PlatformFailure(Box::new(Arc::new(io::Error::new(
            ErrorKind::PermissionDenied,
            "test",
        )))),
        _ => panic!(),
    }
}

fn details(e: CredentialStoreError) -> String {
    let message = e.message();
    assert_eq!(message, format!("{e:?}"));
    let source = e.source().is_some();
    let reason = e.failure_reason().unwrap_or("");
    let kind = io::Error::from(e).kind();
    format!("{message}|{source}|{reason}|{kind:?}")
}

fn run(store: &MockKeyringStore, row: &[String]) -> Result<String, CredentialStoreError> {
    let [op, service, account, value] = row else {
        panic!()
    };
    Ok(match op.as_str() {
        "default-load" => {
            serde_json::to_string(&DefaultKeyringStore.load(service, account)?).unwrap()
        }
        "default-save" => {
            DefaultKeyringStore.save(service, account, value)?;
            "ok".into()
        }
        "default-delete" => DefaultKeyringStore.delete(service, account)?.to_string(),
        "error" => details(CredentialStoreError::new(error(value))),
        "inject" => {
            store.set_error(account, error(value));
            "ok".into()
        }
        "contains" => store.contains(account).to_string(),
        "saved" => serde_json::to_string(&store.saved_value(account)).unwrap(),
        "load" => serde_json::to_string(&store.load(service, account)?).unwrap(),
        "save" => {
            store.save(service, account, value)?;
            "ok".into()
        }
        "delete" => store.delete(service, account)?.to_string(),
        _ => panic!(),
    })
}

fn main() {
    keyring::set_default_credential_builder(Box::new(Fixture));
    let rows: Vec<Vec<String>> = serde_json::from_reader(io::stdin()).unwrap();
    let store = MockKeyringStore::default();
    let results: Vec<_> = rows
        .iter()
        .map(|row| run(&store, row).unwrap_or_else(details))
        .collect();
    println!("{}", serde_json::to_string(&results).unwrap());
}
