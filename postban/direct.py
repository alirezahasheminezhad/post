"""Send post.ir traffic out of the real network card, so a VPN (proxy or TUN mode) does not carry it. Windows only."""
import json, os, random, socket, struct, subprocess
import requests
from requests.adapters import HTTPAdapter

PS = ("Get-NetAdapter -Physical | ? Status -eq 'Up' | % { $c = Get-NetIPConfiguration -InterfaceIndex $_.ifIndex; "
      "if ($c.IPv4DefaultGateway) { @{i=$_.ifIndex; dns=@(($c.DNSServer | ? AddressFamily -eq 2).ServerAddresses)} } } "
      "| Select-Object -First 1 | ConvertTo-Json -Compress")
HOST = "tracking.post.ir"
_ip = None
_real_getaddrinfo = socket.getaddrinfo

def _getaddrinfo(host, *a, **k):
    return _real_getaddrinfo(_ip if host == HOST and _ip else host, *a, **k)

socket.getaddrinfo = _getaddrinfo  # TLS still checks the certificate against the host name

def answer_ip(data):
    """First A record of a DNS reply, or None."""
    def skip(p):
        while data[p] and data[p] < 192:
            p += data[p] + 1
        return p + (2 if data[p] >= 192 else 1)
    p = 12
    for _ in range(struct.unpack("!H", data[4:6])[0]):
        p = skip(p) + 4
    for _ in range(struct.unpack("!H", data[6:8])[0]):
        p = skip(p)
        kind, _cls, _ttl, size = struct.unpack("!HHIH", data[p:p + 10])
        p += 10
        if kind == 1 and size == 4:
            return socket.inet_ntoa(data[p:p + 4])
        p += size

def resolve(servers, option):
    """Ask DNS through the real card too: a VPN's DNS may return a fake address."""
    query = struct.pack("!HHHHHH", random.getrandbits(16), 0x0100, 1, 0, 0, 0)
    query += b"".join(bytes([len(x)]) + x.encode() for x in HOST.split(".")) + b"\0\0\1\0\1"
    for server in servers + ["8.8.8.8"]:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            try:
                s.setsockopt(*option)
                s.settimeout(4)
                s.connect((server, 53))
                s.send(query)
                data = s.recv(1500)
                ip = answer_ip(data) if data[:2] == query[:2] else None
                if ip:
                    return ip
            except (OSError, IndexError, struct.error):
                pass

class Bound(HTTPAdapter):
    def __init__(self, option):
        self.option = option
        super().__init__()

    def init_poolmanager(self, *a, **k):
        super().init_poolmanager(*a, socket_options=[self.option], **k)

def session(bound=True):
    global _ip
    _ip = None
    s = requests.Session()
    s.trust_env = False  # ignore system/env proxy
    if os.name != "nt" or not bound:
        return s
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", PS], capture_output=True, text=True,
                             timeout=30, creationflags=subprocess.CREATE_NO_WINDOW).stdout
        card = json.loads(out)
    except (OSError, subprocess.SubprocessError, ValueError):
        raise requests.ConnectionError("کارت شبکه‌ی متصل به اینترنت پیدا نشد")
    option = (socket.IPPROTO_IP, 31, struct.pack("!I", card["i"]))  # 31 = IP_UNICAST_IF
    _ip = resolve(card["dns"], option)
    s.mount("https://", Bound(option))
    return s
