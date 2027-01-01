use crate::{ErrCode, Result};
use std::{
    io::ErrorKind,
    net::{TcpStream, ToSocketAddrs},
    time::{Duration, Instant},
};
use tungstenite::{
    client_tls_with_config, handshake::HandshakeError, protocol::WebSocketConfig,
    stream::MaybeTlsStream, Error, Message, WebSocket,
};

const ORIGIN: &str = "wss://ws-openapi.hanaw.com:19443";
const LIMIT: usize = 1024 * 1024;
pub trait Socket {
    fn send(&mut self, text: String) -> Result<()>;
    fn poll(&mut self, timeout: Duration) -> Result<Option<String>>;
}
impl<S: Socket + ?Sized> Socket for Box<S> {
    fn send(&mut self, text: String) -> Result<()> {
        (**self).send(text)
    }
    fn poll(&mut self, timeout: Duration) -> Result<Option<String>> {
        (**self).poll(timeout)
    }
}
pub struct Transport {
    ws: WebSocket<MaybeTlsStream<TcpStream>>,
    last_ping: Instant,
    waiting: Option<[u8; 8]>,
    tick: u64,
    timeout: Duration,
}

fn classify(e: Error) -> ErrCode {
    match e {
        Error::Http(response) if !response.status().is_server_error() => "handshake_rejected",
        Error::Tls(_) => "tls_verification_failed",
        Error::Io(e) if e.kind() == ErrorKind::InvalidData => "tls_verification_failed",
        Error::Capacity(_) | Error::Utf8(_) => "invalid_frame",
        _ => "disconnected",
    }
    .into()
}

pub fn open(timeout: Duration) -> Result<Transport> {
    // @source https://developers.hanaw.com/apis/websocket-guide
    // @rule TLS 목적지와 SNI를 고정한다. 핸드셰이크에는 인증 헤더를 넣지 않는다.
    let end = Instant::now() + timeout;
    let remaining = || end.saturating_duration_since(Instant::now());
    let mut addrs = ("ws-openapi.hanaw.com", 19443)
        .to_socket_addrs()
        .map_err(|_| "disconnected")?;
    let tcp = addrs
        .find_map(|addr| TcpStream::connect_timeout(&addr, remaining()).ok())
        .ok_or("disconnected")?;
    tcp.set_nodelay(true).map_err(|_| "disconnected")?;
    tcp.set_read_timeout(Some(remaining()))
        .map_err(|_| "disconnected")?;
    tcp.set_write_timeout(Some(remaining()))
        .map_err(|_| "disconnected")?;
    let cfg = WebSocketConfig::default()
        .max_message_size(Some(LIMIT))
        .max_frame_size(Some(LIMIT))
        .write_buffer_size(0);
    let (ws, _) = client_tls_with_config(ORIGIN, tcp, Some(cfg), None).map_err(|e| match e {
        HandshakeError::Failure(e) => classify(e),
        HandshakeError::Interrupted(_) => ErrCode::from("disconnected"),
    })?;
    if !matches!(ws.get_ref(), MaybeTlsStream::Rustls(_)) {
        return Err("tls_verification_failed".into());
    }
    Ok(Transport {
        ws,
        last_ping: Instant::now(),
        waiting: None,
        tick: 0,
        timeout: Duration::ZERO,
    })
}

impl Socket for Transport {
    fn send(&mut self, text: String) -> Result<()> {
        self.ws.send(Message::Text(text.into())).map_err(classify)
    }
    fn poll(&mut self, timeout: Duration) -> Result<Option<String>> {
        // @edge 호가가 바뀌지 않는 시간에는 시세 대신 표준 Pong 수신으로 연결을 확인한다.
        if self.last_ping.elapsed() >= Duration::from_secs(20) {
            if self.waiting.is_some() {
                return Err("disconnected".into());
            }
            self.tick += 1;
            let id = self.tick.to_be_bytes();
            self.ws
                .send(Message::Ping(id.to_vec().into()))
                .map_err(classify)?;
            self.last_ping = Instant::now();
            self.waiting = Some(id);
        }
        if self.timeout != timeout {
            let MaybeTlsStream::Rustls(stream) = self.ws.get_ref() else {
                return Err("tls_verification_failed".into());
            };
            stream
                .sock
                .set_read_timeout(Some(timeout))
                .map_err(|_| "disconnected")?;
            self.timeout = timeout;
        }
        match self.ws.read() {
            Ok(Message::Text(text)) => return Ok(Some(text.to_string())),
            Ok(Message::Ping(_)) => self.ws.flush().map_err(classify)?,
            Ok(Message::Pong(data)) => {
                if self.waiting.is_some_and(|v| data.as_ref() == v) {
                    self.waiting = None;
                }
            }
            Ok(Message::Close(reason)) => {
                if reason
                    .is_some_and(|r| matches!(u16::from(r.code), 1002 | 1003 | 1007 | 1008 | 1009))
                {
                    return Err("protocol_rejected".into());
                }
                return Err("disconnected".into());
            }
            Ok(_) => return Err("invalid_frame".into()),
            Err(Error::Io(e))
                if matches!(e.kind(), ErrorKind::WouldBlock | ErrorKind::TimedOut) => {}
            Err(e) => return Err(classify(e)),
        }
        Ok(None)
    }
}
impl Drop for Transport {
    fn drop(&mut self) {
        let _ = self.ws.close(None);
    }
}
