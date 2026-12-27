// reqwest publicly reexports the url crate's Url. No HTTP stack is needed here.
extern crate url as reqwest;
use policy::{DestinationPolicy, NetworkPolicyController};
use serde::Deserialize;
use std::collections::{BTreeMap, BTreeSet};
use url::Url;

struct Snapshot {
    local: DestinationPolicy,
}
include!("requirements.rs");

fn main() {
    let cases: Vec<[String; 3]> = serde_json::from_reader(std::io::stdin()).unwrap();
    for [text, script, response] in cases {
        let c = NetworkPolicyController::default();
        let p = c.policy();
        let account = p.clone().for_current_account();
        let initial = p.revision();
        let mut changes = p.changes().unwrap();
        let url = Url::parse(&text).unwrap();
        let local = DestinationPolicy::Restricted {
            allowed_hosts: BTreeSet::from([
                "example.com".into(),
                "[::1]".into(),
                "127.0.0.1".into(),
                "xn--9ca.test".into(),
            ]),
        };
        let server = Snapshot {
            local: local.clone(),
        }
        .destinations(serde_json::from_str(&response).unwrap());
        let mut held: Vec<policy::NetworkPermit> = vec![];
        let mut trace = vec![];
        for step in script.chars() {
            let revision = p.revision();
            let result = match step {
                'u' => c
                    .publish(revision, DestinationPolicy::Unrestricted)
                    .to_string(),
                'r' => c.publish(revision, local.clone()).to_string(),
                'd' => c
                    .publish(
                        revision,
                        DestinationPolicy::Restricted {
                            allowed_hosts: BTreeSet::new(),
                        },
                    )
                    .to_string(),
                's' => c
                    .publish(initial, DestinationPolicy::Unrestricted)
                    .to_string(),
                'x' => {
                    p.invalidate();
                    "".into()
                }
                'f' => {
                    c.unavailable(revision);
                    "".into()
                }
                'o' => {
                    c.unavailable(initial);
                    "".into()
                }
                'm' => {
                    if let Some(rules) = server.clone() {
                        c.publish(revision, rules).to_string()
                    } else {
                        c.unavailable(revision);
                        "".into()
                    }
                }
                _ => {
                    let acquired = match step {
                        'a' => account.acquire(&url),
                        'k' => p.acquire_for_unsupported_sdk(),
                        _ => p.acquire(&url),
                    };
                    match acquired {
                        Ok(permit) => {
                            held.push(permit);
                            "ok".into()
                        }
                        Err(e) => e.to_string(),
                    }
                }
            };
            let changed = changes.has_changed().unwrap();
            changes.borrow_and_update();
            let active: String = held
                .iter()
                .map(|v| if v.check().is_ok() { '1' } else { '0' })
                .collect();
            trace.push(format!("{result}/{changed}/{active}"));
        }
        println!("{}", serde_json::to_string(&trace).unwrap());
    }
}
