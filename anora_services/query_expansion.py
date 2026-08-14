"""Lightweight query-expansion helpers (synonym / related-term lookup)."""

import re
from typing import Dict, List, Set


def _normalize_terms(text: str) -> Set[str]:
    return set(re.findall(r"[a-z0-9]{3,}", (text or "").lower()))


# ---------------------------------------------------------------------------
# Query expansion -- lightweight synonym/related-term lookup
# ---------------------------------------------------------------------------

_SYNONYM_MAP: Dict[str, List[str]] = {
    # Networking
    "vlan": ["trunk", "trunking", "switch", "tagged"],
    "trunking": ["vlan", "trunk", "802.1q"],
    "dns": ["domain", "nameserver", "resolve", "nslookup"],
    "dhcp": ["lease", "ip address", "scope"],
    "subnet": ["subnetting", "mask", "cidr", "network"],
    "subnetting": ["subnet", "mask", "cidr"],
    "firewall": ["rule", "filter", "opnsense", "watchguard", "nat"],
    "router": ["routing", "gateway", "static route", "nat"],
    "routing": ["router", "route", "gateway", "static"],
    "nat": ["network address translation", "masquerade", "port forwarding"],
    "vpn": ["tunnel", "ipsec", "openvpn", "wireguard"],
    "wifi": ["wireless", "wlan", "ssid", "access point"],
    "radius": ["authentication", "802.1x", "aaa"],
    # Systems
    "active directory": ["domain controller", "gpo", "ldap", "dns"],
    "gpo": ["group policy", "active directory", "policy"],
    "server": ["windows server", "domeincontroller", "backup"],
    "linux": ["bash", "ubuntu", "permissions", "terminal"],
    "permissions": ["chmod", "acl", "rights", "machtigingen"],
    "backup": ["windows server backup", "restore", "recovery"],
    # Security
    "wireshark": ["packet", "capture", "http", "telnet", "ssh"],
    "nmap": ["scan", "port", "network scan"],
    "security": ["firewall", "ids", "ips", "wachtwoord", "password"],
    # Dutch terms
    "machtigingen": ["permissions", "rechten", "share"],
    "wachtwoord": ["password", "security", "complex"],
    "netwerk": ["network", "vlan", "switch", "router"],
    # Monitoring / support
    "monitoring": ["rmm", "proactieve", "sla", "alert"],
    "troubleshooting": ["diagnose", "analyse", "stappenplan"],
    "helpdesk": ["support", "ticket", "contact"],
    # Cloud
    "intune": ["microsoft", "cloud", "mdm", "endpoint"],
}


def _expand_query_terms(prompt_terms: Set[str]) -> Set[str]:
    """Return additional search terms based on synonym/related-term lookup."""
    extra: Set[str] = set()
    for term in prompt_terms:
        for key, synonyms in _SYNONYM_MAP.items():
            key_terms = set(key.split())
            if term in key_terms or term == key:
                extra.update(_normalize_terms(" ".join(synonyms)))
            for syn in synonyms:
                if term in _normalize_terms(syn):
                    extra.update(_normalize_terms(key))
                    break
    return extra - prompt_terms
