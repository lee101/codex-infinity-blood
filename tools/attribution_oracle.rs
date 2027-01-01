// Project only the extension API types. The contributor comes from the pinned checkout.
extern crate self as codex_extension_api;
extern crate self as serde_json;
mod world_state {
    include!("world_state.rs");
}
use world_state::*;

pub enum Value {
    Bool(bool),
    Null,
}
pub enum PreviousWorldStateSection {
    Unknown,
    Absent,
    Known(Value),
}
pub struct RenderedWorldStateFragment {
    role: &'static str,
    markers: (&'static str, &'static str),
    text: &'static str,
}
pub fn input_text(text: &'static str) -> &'static str {
    text
}
impl RenderedWorldStateFragment {
    pub fn new(
        role: &'static str,
        markers: (&'static str, &'static str),
        text: &'static str,
    ) -> Self {
        Self {
            role,
            markers,
            text,
        }
    }
}
type Matcher = Box<dyn Fn(&str, &str) -> bool>;
type Render =
    Box<dyn Fn(PreviousWorldStateSection) -> (Option<Value>, Option<RenderedWorldStateFragment>)>;
pub struct WorldStateSectionContribution {
    id: &'static str,
    render: Render,
    legacy: Matcher,
    retained: Matcher,
}
impl WorldStateSectionContribution {
    pub fn new(
        id: &'static str,
        f: impl Fn(PreviousWorldStateSection) -> (Option<Value>, Option<RenderedWorldStateFragment>)
        + 'static,
    ) -> Self {
        Self {
            id,
            render: Box::new(f),
            legacy: Box::new(|_, _| false),
            retained: Box::new(|_, _| false),
        }
    }
    pub fn with_legacy_matcher(mut self, f: impl Fn(&str, &str) -> bool + 'static) -> Self {
        self.legacy = Box::new(f);
        self
    }
    pub fn with_retained_fragment_matcher(
        mut self,
        f: impl Fn(&str, &str) -> bool + 'static,
    ) -> Self {
        self.retained = Box::new(f);
        self
    }
}

fn hex(s: &str) -> String {
    s.bytes().map(|b| format!("{b:02x}")).collect()
}

#[derive(Clone, Copy)]
struct Policy {
    auth_generation: u64,
    retry_at: Option<u64>,
}
fn replace(policy: Policy, cached: Option<Policy>) -> bool {
    let timed_out = policy.retry_at.is_some();
    // INSERT_REPLACEMENT
}
fn main() {
    use PreviousWorldStateSection::*;
    let marked = format!("<git_attribution>{ENABLED_INSTRUCTIONS}</git_attribution>");
    let inputs = [
        marked.clone(),
        format!("\u{2003}{marked}\u{00a0}"),
        marked.replace(
            "Generated with [Codex](https://openai.com/codex/).",
            "Generated with Codex.",
        ),
        marked.replace("Co-authored-by:", "Written-by:"),
        marked.replace("</git_attribution>", ""),
        format!("prefix{marked}"),
        format!("{marked}suffix"),
        LEGACY_COMMIT_ATTRIBUTION_INSTRUCTIONS.to_string(),
        format!("\n{LEGACY_COMMIT_ATTRIBUTION_INSTRUCTIONS}\t"),
        DISABLED_INSTRUCTIONS.to_string(),
        String::new(),
    ];
    for enabled in [false, true] {
        let c = git_attribution_world_state_section(enabled);
        for (label, previous) in [
            ("Unknown", Unknown),
            ("Absent", Absent),
            ("Enabled", Known(Value::Bool(true))),
            ("Other", Known(Value::Bool(false))),
            ("Other", Known(Value::Null)),
        ] {
            let (Some(Value::Bool(state)), fragment) = (c.render)(previous) else {
                panic!()
            };
            let rendered = if let Some(f) = fragment {
                format!("{}|{}|{}|{}", f.role, f.markers.0, f.markers.1, hex(f.text))
            } else {
                String::new()
            };
            println!("section {enabled} {label} {}|{state}|{rendered}", c.id);
        }
        for role in ["developer", "user", "system"] {
            for text in &inputs {
                println!(
                    "match {enabled} {role} {} {} {}",
                    (c.legacy)(role, text),
                    (c.retained)(role, text),
                    hex(text)
                );
            }
        }
    }
    for new_timeout in [false, true] {
        for old_generation in 0..=3 {
            for old_timeout in [false, true] {
                let new = Policy {
                    auth_generation: 2,
                    retry_at: new_timeout.then_some(5),
                };
                let old = (old_generation != 0).then_some(Policy {
                    auth_generation: old_generation,
                    retry_at: old_timeout.then_some(5),
                });
                println!(
                    "cache {new_timeout} {old_generation} {old_timeout} {}",
                    replace(new, old)
                );
            }
        }
    }
}
