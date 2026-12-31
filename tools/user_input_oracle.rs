use codex_protocol::user_input::UserInput;
use codex_user_input::{LocalImagePreparation, ResolvedUserInput, snapshot_local_user_input};
use serde_json::json;

fn render(items: &[ResolvedUserInput], mode: LocalImagePreparation) {
    let (message, mapping) = ResolvedUserInput::into_message(items, mode);
    let output = json!({
        "message": message,
        "image_positions": mapping.image_positions,
        "kinds": mapping.kinds,
        "sources": mapping.sources,
    });
    println!("{output}");
}

fn main() {
    let mut inputs: Vec<UserInput> = serde_json::from_reader(std::io::stdin()).unwrap();
    let captured: Vec<_> = inputs
        .iter()
        .cloned()
        .map(ResolvedUserInput::from_client)
        .collect();
    let mut errors = Vec::new();
    for input in &mut inputs {
        let original = input.clone();
        let error = snapshot_local_user_input(input).err();
        if error.is_some() {
            assert_eq!(*input, original);
        }
        errors.push(error.map(|e| e.to_string()));
    }
    println!("{}", json!(errors));
    std::fs::remove_file("one #.png").unwrap();
    std::fs::remove_file("voice.WaV").unwrap();
    render(&captured, LocalImagePreparation::Process);
    render(&captured, LocalImagePreparation::Defer);
    let snapshots: Vec<_> = inputs
        .into_iter()
        .map(ResolvedUserInput::from_client)
        .collect();
    render(&snapshots, LocalImagePreparation::Process);
}
