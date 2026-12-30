use super::{HttpClientFactory, io};

pub async fn ensure_oss_ready(
    model: Option<&str>,
    url: &str,
    _: HttpClientFactory,
) -> io::Result<()> {
    if url == "local" && model == Some("custom") {
        Ok(())
    } else {
        Err(io::Error::new(io::ErrorKind::InvalidData, "setup"))
    }
}
