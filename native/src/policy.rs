use std::net::{IpAddr, Ipv4Addr, Ipv6Addr, SocketAddr};
use std::time::Duration;
use tokio::net::{lookup_host, TcpStream};
use tokio::time::{sleep, timeout};
use tokio::task::JoinSet;
use wisp_mux::packet::{CloseReason, ConnectPacket, StreamType};

// Restrict egress to public web destinations. Reject non-global, mapped, multicast,
// benchmarking and documentation ranges, rather than trusting an initial DNS lookup.
pub fn public_v4(ip: Ipv4Addr) -> bool {
    let [a,b,c,_] = ip.octets();
    !(a == 0 || a == 10 || a == 127 || a >= 224
        || (a == 100 && (64..=127).contains(&b))
        || (a == 169 && b == 254)
        || (a == 172 && (16..=31).contains(&b))
        || (a == 192 && (b == 168 || (b == 0 && (c == 0 || c == 2)) || (b == 88 && c == 99)))
        || (a == 198 && (b == 18 || b == 19 || (b == 51 && c == 100)))
        || (a == 203 && b == 0 && c == 113))
}
pub fn public_v6(ip: Ipv6Addr) -> bool {
    let [a,b,_,_,_,_,_,_] = ip.segments();
    // Conservative global unicast only; exclude special-use prefixes and 6to4.
    (a & 0xe000) == 0x2000
        && !(a == 0x2001 && (b < 0x0200 || b == 0x0db8))
        && a != 0x2002 && a != 0x3fff
}
pub fn public_ip(ip: IpAddr) -> bool {
    match ip { IpAddr::V4(ip) => public_v4(ip), IpAddr::V6(ip) => public_v6(ip) }
}
pub fn normalize_host(host: &str) -> Option<String> {
    // Reject oversized input before allocation and reject special-use hostnames
    // before consulting DNS. Resolved addresses are still checked below.
    if host.len() > 254 || !host.is_ascii() { return None; }
    let host = host.strip_suffix('.').unwrap_or(host).to_ascii_lowercase();
    if host.len() > 253 || !host.contains('.') || host.parse::<IpAddr>().is_ok()
        || host.ends_with(".localhost") || host.ends_with(".local") || host.ends_with(".internal")
        || host.ends_with(".home.arpa") {
        return None;
    }
    if !host.split('.').all(|part| !part.is_empty() && part.len() <= 63
        && !part.starts_with('-') && !part.ends_with('-')
        && part.bytes().all(|c| c.is_ascii_alphanumeric() || c == b'-')) {
        return None;
    }
    // Reject numeric final labels (including alternate IPv4 literal spellings).
    if host.rsplit('.').next()?.bytes().all(|c| c.is_ascii_digit()) { return None; }
    Some(host)
}
pub fn validate(packet: &ConnectPacket) -> Result<String, CloseReason> {
    if packet.stream_type != StreamType::Tcp || !matches!(packet.port, 80 | 443) {
        return Err(CloseReason::ServerStreamBlockedAddress);
    }
    normalize_host(&packet.host).ok_or(CloseReason::ServerStreamBlockedAddress)
}
pub async fn connect(host: &str, port: u16) -> Result<TcpStream, CloseReason> {
    timeout(Duration::from_secs(12), async {
        // Absolute name avoids resolver search-suffix expansion.
        let mut addrs: Vec<SocketAddr> = lookup_host((format!("{host}."), port))
            .await.map_err(|_| CloseReason::ServerStreamUnreachable)?.collect();
        if addrs.is_empty() { return Err(CloseReason::ServerStreamUnreachable); }
        // Reject mixed public/private DNS answers, not merely private selected addresses.
        if addrs.iter().any(|addr| !public_ip(addr.ip())) {
            return Err(CloseReason::ServerStreamBlockedAddress);
        }
        // Race at most four already-validated addresses, staggering attempts
        // by 250 ms and preferring IPv4. No repeated DNS lookup or unrestricted dial.
        // Drop the JoinSet on success to cancel all other connection attempts.
        let mut ipv4 = Vec::new();
        let mut ipv6 = Vec::new();
        for addr in addrs.drain(..) {
            let group = if addr.is_ipv4() { &mut ipv4 } else { &mut ipv6 };
            if !group.contains(&addr) { group.push(addr); }
        }
        let mut v4 = ipv4.into_iter();
        let mut v6 = ipv6.into_iter();
        let mut candidates = Vec::with_capacity(4);
        for i in 0..4 {
            let next = if i % 2 == 0 {v4.next().or_else(||v6.next())}
                else {v6.next().or_else(||v4.next())};
            let Some(addr) = next else {break;};
            candidates.push(addr);
        }
        let mut candidates = candidates.into_iter();
        let mut attempts = JoinSet::new();
        let Some(first) = candidates.next() else {return Err(CloseReason::ServerStreamUnreachable);};
        attempts.spawn(async move { timeout(Duration::from_secs(3),TcpStream::connect(first)).await });
        let mut next = candidates.next();
        while !attempts.is_empty() {
            tokio::select! {
                result = attempts.join_next() => {
                    if let Some(Ok(Ok(Ok(socket)))) = result {
                        let _ = socket.set_nodelay(true);
                        return Ok(socket);
                    }
                    // An immediate failure need not wait for the next 250 ms slot.
                    if let Some(addr) = next.take() {
                        attempts.spawn(async move { timeout(Duration::from_secs(3),TcpStream::connect(addr)).await });
                        next = candidates.next();
                    }
                }
                _ = sleep(Duration::from_millis(250)), if next.is_some() => {
                    let addr = next.take().expect("next candidate");
                    attempts.spawn(async move { timeout(Duration::from_secs(3),TcpStream::connect(addr)).await });
                    next = candidates.next();
                }
            }
        }
        Err(CloseReason::ServerStreamUnreachable)
    }).await.unwrap_or(Err(CloseReason::ServerStreamConnectionTimedOut))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn deny_private_and_special_addresses() {
        for ip in ["0.0.0.0","127.0.0.1","10.0.0.1","172.31.1.1","192.168.1.1",
            "169.254.169.254","100.64.0.1","192.0.2.1","198.18.0.1","198.51.100.1",
            "203.0.113.1","224.0.0.1","255.255.255.255","::1","::","::ffff:8.8.8.8",
            "fc00::1","fe80::1","ff02::1","2001:db8::1","2002::1","3fff::1","64:ff9b::1"] {
            assert!(!public_ip(ip.parse().unwrap()), "{ip}");
        }
        for ip in ["8.8.8.8","1.1.1.1","2606:4700:4700::1111","2001:4860:4860::8888"] {
            assert!(public_ip(ip.parse().unwrap()), "{ip}");
        }
    }
    #[test]
    fn reject_literal_and_non_web_targets() {
        for host in ["localhost","127.0.0.1","[::1]","2130706433","0177.0.0.1","foo..bar",
            "example.com:443","-bad.example","bad.example/path","foo.localhost.",
            "foo.local","foo.internal","router.home.arpa"] {
            assert!(normalize_host(host).is_none(), "{host}");
        }
        assert_eq!(normalize_host("EXAMPLE.COM.").as_deref(),Some("example.com"));
        for (stream_type,port) in [(StreamType::Udp,443),(StreamType::Tcp,22)] {
            assert!(validate(&ConnectPacket {stream_type,port,host:"example.com".into()}).is_err());
        }
    }
}
