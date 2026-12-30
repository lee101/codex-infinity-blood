use super::{HttpClientFactory, io};

pub struct OllamaClient;
impl OllamaClient {
    pub async fn connect(url: &str, _: HttpClientFactory) -> io::Result<Self> {
        if url == "local" {
            Ok(Self)
        } else {
            Err(io::Error::new(io::ErrorKind::TimedOut, "connect"))
        }
    }
}

pub async fn ensure_responses_supported(_: &OllamaClient) -> io::Result<()> {
    Err(io::Error::new(io::ErrorKind::InvalidData, "version"))
}

pub async fn ensure_oss_ready(_: Option<&str>, _: &OllamaClient) -> io::Result<()> {
    unreachable!("version check must fail first")
}
