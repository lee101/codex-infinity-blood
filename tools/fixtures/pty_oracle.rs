use codex_utils_pty::{Command, DescriptorPolicy, ProcessMode};
use std::ffi::OsString;
use std::os::unix::ffi::OsStringExt;
use std::os::unix::process::ExitStatusExt;

fn main() -> std::io::Result<()> {
    codex_utils_pty::init_spawn_helper(std::env::args_os());
    let args = std::env::args().skip(1).collect::<Vec<_>>();
    let mut command = Command::new(&args[1]);
    command
        .current_dir(&args[2])
        .args(&args[3..])
        .env("PATH", "bin:/usr/bin:/bin")
        .env("KEY", "spaces and = signs")
        .arg0("probe-arg")
        .process_mode(ProcessMode::NewSession)
        .descriptor_policy(DescriptorPolicy::Explicit);
    if args[0] == "raw" {
        command.arg(OsString::from_vec(vec![255, 252]));
    }
    if args[0] == "large" {
        command.env("PAD", "a".repeat(100_000));
    }
    if args[0] == "helper" || args[0] == "large" {
        command.terminate_on_parent_death();
    }
    tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()?
        .block_on(async {
            let child = match command.spawn() {
                Ok(child) => child,
                Err(error) => {
                    println!("[{}]", error.raw_os_error().unwrap_or(-1));
                    return Ok(());
                }
            };
            let output = child.wait_with_output().await?;
            let code = output
                .status
                .code()
                .unwrap_or_else(|| 128 + output.status.signal().unwrap());
            println!("[{code},{:?},{:?}]", output.stdout, output.stderr);
            Ok(())
        })
}
