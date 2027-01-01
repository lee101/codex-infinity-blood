// The parity driver inserts the upstream policy bodies into these offline fixtures.
// No thread is started. Injection and submission terminate at distinct spy errors.
#![allow(dead_code, unused_variables)]
use std::pin::Pin;
use std::task::{Context, Poll, Waker};

enum Feature {
    AgentMessageBoard,
    AgentMessageBoardMcp,
    MultiAgentV2,
}
struct Flags(u8);
impl Flags {
    fn enabled(&self, feature: Feature) -> bool {
        self.0 & (1 << feature as u8) != 0
    }
}
struct Options {
    message_board_in_memory: bool,
    message_board_remote: Option<()>,
    disable_native_tools: bool,
}
struct Config {
    features: Flags,
    ephemeral: bool,
    multi_agent_v2: Options,
}
impl Config {
    fn http_client_factory(&self) {}
    fn sqlite_config(&self) -> &() {
        &()
    }
}
#[derive(Debug)]
enum BoardBackend {
    Mcp,
    Connected(()),
    Remote { config: (), http: () },
    InMemory,
    Local(()),
}

fn select(mask: u8) -> Option<BoardBackend> {
    let config = Config {
        features: Flags(mask),
        ephemeral: mask & 8 != 0,
        multi_agent_v2: Options {
            message_board_in_memory: mask & 16 != 0,
            message_board_remote: (mask & 32 != 0).then_some(()),
            disable_native_tools: false,
        },
    };
    let connection = (mask & 64 != 0).then_some(());
    // INSERT_SELECTION
    Some(backend)
}

struct PostMetadata {
    author: String,
    channel_name: String,
    message_id: String,
    thread_id: String,
}
struct PostPreview {
    metadata: PostMetadata,
    text_preview: String,
    truncated: bool,
}
impl PostPreview {
    // INSERT_TEXT
}
type ThreadId = u8;
type BoxFuture<'a, T> = Pin<Box<dyn Future<Output = T> + 'a>>;
type Result<T> = std::result::Result<T, CodexErr>;
enum CodexErr {
    InvalidRequest(String),
    ThreadNotFound(u8),
    Submit,
    Inject,
}
type CodexErrorDetails = CodexErr;
impl CodexErr {
    fn details(&self) -> &Self {
        self
    }
}
enum NotificationDelivery {
    SkippedInactive,
    Accepted,
}
enum NotificationRoute {
    Injection,
    Native,
}
struct InterAgentCommunication {
    author: String,
    recipient: String,
    content: String,
}
impl InterAgentCommunication {
    fn new(
        author: String,
        recipient: String,
        others: Vec<()>,
        content: String,
        trigger: bool,
    ) -> Self {
        assert!(others.is_empty() && !trigger);
        Self {
            author,
            recipient,
            content,
        }
    }
    fn to_model_input_item(&self) {}
}
enum Op {
    InterAgentCommunication {
        communication: InterAgentCommunication,
        start_options: (),
    },
}
struct MultiAgentVersion(bool);
impl MultiAgentVersion {
    fn uses_v2_runtime(self) -> bool {
        self.0
    }
}
struct Recipient {
    v2: bool,
    disabled: bool,
}
struct Runtime {
    multi_agent_v2: Options,
}
impl Recipient {
    fn multi_agent_version(&self) -> Option<MultiAgentVersion> {
        Some(MultiAgentVersion(self.v2))
    }
    async fn config(&self) -> Runtime {
        Runtime {
            multi_agent_v2: Options {
                message_board_in_memory: false,
                message_board_remote: None,
                disable_native_tools: self.disabled,
            },
        }
    }
    async fn inject_response_items(&self, _: Vec<()>) -> Result<()> {
        Err(CodexErr::Inject)
    }
    async fn submit(&self, _: Op) -> Result<()> {
        Err(CodexErr::Submit)
    }
}
struct Host {
    notification_route: NotificationRoute,
    remote_notifications: bool,
    user: Recipient,
}
impl Host {
    async fn actor(&self, id: ThreadId) -> Result<&Recipient> {
        if id == 0 {
            return Err(CodexErr::ThreadNotFound(id));
        }
        Ok(&self.user)
    }
    async fn registered_path(&self, _: &Recipient) -> Result<String> {
        Ok("/root/child".into())
    }
    // INSERT_NOTIFY
}

struct Connection {
    id: u8,
    database: std::sync::OnceLock<Vec<u8>>,
}
impl Connection {
    fn identity(&self) -> u8 {
        self.id
    }
    // INSERT_SAME_BOARD
}

fn main() {
    for mask in 0..16 {
        let a = Connection {
            id: 1,
            database: Default::default(),
        };
        let b = Connection {
            id: if mask & 1 == 0 { 1 } else { 2 },
            database: Default::default(),
        };
        if mask & 2 != 0 {
            a.database.set(vec![1]).unwrap();
        }
        if mask & 4 != 0 {
            b.database
                .set(vec![if mask & 8 == 0 { 1 } else { 2 }])
                .unwrap();
        }
        println!("{}", a.same_board(&b));
    }
    for mask in 0..128 {
        println!(
            "{}",
            match select(mask) {
                None => "None",
                Some(BoardBackend::Mcp) => "Mcp",
                Some(BoardBackend::Connected(_)) => "Connected",
                Some(BoardBackend::Remote { .. }) => "Remote",
                Some(BoardBackend::InMemory) => "InMemory",
                Some(BoardBackend::Local(_)) => "Local",
            }
        );
    }
    for mask in 0..32 {
        let host = Host {
            notification_route: if mask & 1 != 0 {
                NotificationRoute::Injection
            } else {
                NotificationRoute::Native
            },
            user: Recipient {
                v2: mask & 2 != 0,
                disabled: mask & 4 != 0,
            },
            remote_notifications: mask & 8 != 0,
        };
        for n in [0, 398, 409, 420, 512] {
            let post = PostPreview {
                metadata: PostMetadata {
                    author: "/root".into(),
                    channel_name: "news".into(),
                    message_id: "abcdef01-0000-0000-0000-000000000001".into(),
                    thread_id: "abcdef01-0000-0000-0000-000000000002".into(),
                },
                truncated: n == 409,
                text_preview: "é".repeat(n),
            };
            if mask == 0 {
                println!("{}", post.notification_text().replace('\n', "\\n"))
            }
            let mut task = host.notify(if mask & 16 != 0 { 0 } else { 1 }, post);
            let Poll::Ready(result) = task.as_mut().poll(&mut Context::from_waker(Waker::noop()))
            else {
                panic!()
            };
            println!(
                "{}",
                match result {
                    Err(CodexErr::Submit) => "submit",
                    Err(CodexErr::Inject) => "inject",
                    Err(CodexErr::InvalidRequest(_)) => "budget",
                    Ok(NotificationDelivery::SkippedInactive) => "inactive",
                    _ => panic!("unobserved dispatch"),
                }
            );
        }
    }
}
