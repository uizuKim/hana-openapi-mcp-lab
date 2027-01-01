//! @source https://developers.hanaw.com/apis/websocket-guide
use super::{json, Quotes, R, V};
use std::io::ErrorKind;
use std::net::{TcpStream, ToSocketAddrs};
use std::time::{Duration, Instant};
use tungstenite::{stream::MaybeTlsStream, Error as WsError, Message};

const ADDR: &str = "ws-openapi.hanaw.com:19443";
const MAX_FRAMES: usize = 200000;

impl Quotes {
    /// @rule 정해진 시세 채널만 구독하고 오류 원문은 보관하지 않는다.
    pub(super) fn capture(&self, symbol: &str, channels: &[&str], duration: u64) -> R<Vec<V>> {
        super::logic::check_symbol(symbol)?;
        let token = &self.token;
        let mut frames = vec![];
        let timeout = Duration::from_secs(5);
        let tcp = ADDR
            .to_socket_addrs()
            .map_err(|_| "transport_error")?
            .find_map(|a| TcpStream::connect_timeout(&a, timeout).ok())
            .ok_or("transport_error")?;
        tcp.set_read_timeout(Some(timeout))
            .map_err(|_| "transport_error")?;
        tcp.set_write_timeout(Some(timeout))
            .map_err(|_| "transport_error")?;
        let config =
            tungstenite::protocol::WebSocketConfig::default().max_message_size(Some(262144));
        let (mut sock, _) =
            tungstenite::client_tls_with_config(format!("wss://{ADDR}/"), tcp, Some(config), None)
                .map_err(|_| "transport_error")?;
        for (i, channel) in channels.iter().enumerate() {
            let sub = json!({"channel":channel,"symbols":[symbol]});
            let request = json!({"header":{"authorization":format!("Bearer {token}")},"body":{"subscribe":sub}});
            sock.send(Message::Text(request.to_string().into()))
                .map_err(|_| "transport_error")?;
            // @edge 다음 요청까지의 대기 중에도 첫 구독의 오류를 확인한다.
            let until = Instant::now()
                + if i + 1 == channels.len() {
                    Duration::from_secs(duration)
                } else {
                    Duration::from_millis(550)
                };
            loop {
                let left = until.saturating_duration_since(Instant::now());
                if left.is_zero() {
                    break;
                }
                // @edge 수신 대기 시간은 매번 남은 관측 시간으로 제한한다.
                let socket = match sock.get_ref() {
                    MaybeTlsStream::Rustls(tls) => &tls.sock,
                    _ => return Err("transport_error"),
                };
                socket
                    .set_read_timeout(Some(left))
                    .map_err(|_| "transport_error")?;
                let msg = match sock.read() {
                    Ok(Message::Text(s)) => s,
                    Ok(Message::Close(_)) => return Err("transport_error"),
                    Ok(_) => continue,
                    Err(WsError::Io(e))
                        if matches!(e.kind(), ErrorKind::WouldBlock | ErrorKind::TimedOut) =>
                    {
                        break
                    }
                    Err(_) => return Err("transport_error"),
                };
                let frame: V = serde_json::from_str(&msg).map_err(|_| "invalid_response")?;
                if !frame.is_object() {
                    return Err("invalid_response");
                }
                if frame["type"] == "error" {
                    return Err("subscription_error");
                }
                if frame["type"] != "message"
                    || !channels.contains(&frame["channel"].as_str().unwrap_or(""))
                {
                    continue;
                }
                if frame["symbol"] != symbol {
                    return Err("inconsistent_symbol");
                }
                if !frame["data"].is_object() {
                    return Err("invalid_response");
                }
                frames.push(frame);
                if frames.len() >= MAX_FRAMES {
                    return Err("capture_limit");
                }
            }
        }
        let _ = sock.close(None);
        if frames.is_empty() {
            return Err("no_frames");
        }
        Ok(frames)
    }
}
