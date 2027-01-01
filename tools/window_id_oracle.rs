mod context_window_id;
mod session_id;
mod thread_id;
use context_window_id::ContextWindowId;
use session_id::SessionId;
use std::io::BufRead;
pub use thread_id::ThreadId;

fn main() {
    assert!(ContextWindowId::new_uuid_v7().validated().is_some());
    for line in std::io::stdin().lock().lines() {
        let line = line.unwrap();
        let session = serde_json::from_str::<SessionId>(&line).ok();
        if let Some(id) = session {
            let rollout: thread_id::RolloutId = id.into();
            assert_eq!(id, SessionId::from(rollout));
        }
        let window = serde_json::from_str::<ContextWindowId>(&line).ok();
        let validated = window.as_ref().and_then(ContextWindowId::validated);
        let ordinal = window
            .as_ref()
            .and_then(ContextWindowId::allocation)
            .map(|id| id.ordinal());
        let display = window.as_ref().map(ToString::to_string);
        println!(
            "{}",
            serde_json::to_string(&(session, window, validated, ordinal, display)).unwrap()
        );
    }
}
