use codex_utils_absolute_path::AbsolutePathBuf;
use codex_utils_git_discovery::GitRootDiscovery;
use std::io::Read;
use std::sync::Arc;

#[tokio::main(flavor = "current_thread")]
async fn main() {
    let discovery = Arc::new(GitRootDiscovery::default());
    for path in std::env::args_os().skip(1) {
        std::io::stdin().read_exact(&mut [0]).unwrap();
        let cwd = AbsolutePathBuf::from_absolute_path(path).expect("absolute fixture path");
        let root = discovery.discover(cwd).await;
        println!("{}", serde_json::to_string(&root).unwrap());
    }
}
