import hmac
import os
import threading
import time
from collections import defaultdict, deque

_RL_LOCK = threading.Lock()
_USER_HITS = defaultdict(deque)
_GUILD_HITS = defaultdict(deque)

USER_LIMIT_PER_MIN = int(os.environ.get("POKEMONPILOT_DISCORD_USER_RL", "20"))
GUILD_LIMIT_PER_MIN = int(os.environ.get("POKEMONPILOT_DISCORD_GUILD_RL", "100"))


def verify_api_key(provided_key, remote_addr=""):
    """
    Timing-safe API key verification for Discord bot -> PokémonPilot API requests.
    - When POKEMONPILOT_API_KEY is configured: exact constant-time match REQUIRED.
    - When unset: allow only loopback local development (fails closed for remote IPs).
    """
    expected = os.environ.get("POKEMONPILOT_API_KEY", "").strip()
    if expected:
        if not provided_key:
            return False, "Missing X-API-Key header."
        if not hmac.compare_digest(str(provided_key).strip(), expected):
            return False, "Invalid X-API-Key."
        return True, ""

    require_key = os.environ.get("POKEMONPILOT_REQUIRE_API_KEY", "0") == "1"
    if require_key:
        return False, "Server API key is not configured."
    if str(remote_addr or "") in ("127.0.0.1", "::1", "localhost", ""):
        return True, ""
    return False, "Remote bot access requires POKEMONPILOT_API_KEY to be set."


def _sliding_allow(bucket_map, key, limit, window=60.0):
    now = time.monotonic()
    dq = bucket_map[key]
    cutoff = now - window
    while dq and dq[0] <= cutoff:
        dq.popleft()
    if len(dq) >= limit:
        retry_after = max(1, int(window - (now - dq[0])))
        return False, retry_after
    dq.append(now)
    return True, 0


def check_rate_limit(user_id, guild_id=None, user_limit=None, guild_limit=None):
    """Per-user and per-server sliding window rate limiter."""
    u_lim = int(user_limit if user_limit is not None else USER_LIMIT_PER_MIN)
    g_lim = int(guild_limit if guild_limit is not None else GUILD_LIMIT_PER_MIN)
    with _RL_LOCK:
        ok, retry = _sliding_allow(_USER_HITS, str(user_id or "anon"), u_lim)
        if not ok:
            return False, retry, "user"
        if guild_id:
            ok_g, retry_g = _sliding_allow(_GUILD_HITS, str(guild_id), g_lim)
            if not ok_g:
                return False, retry_g, "guild"
    return True, 0, ""


def reset_rate_limits():
    """Clear in-memory rate-limit buckets (used by tests)."""
    with _RL_LOCK:
        _USER_HITS.clear()
        _GUILD_HITS.clear()


def authorize_guild_command(guild_config, command_name, user_role_ids=None, channel_id=None, is_admin=False):
    """Server-side RBAC authorization for Public and Private Discord servers."""
    cmd = str(command_name or "").strip().lower()
    if not guild_config:
        return True, ""

    if guild_config.get("owner_restricted") and not is_admin:
        return False, "Bot usage is currently restricted by the server owner."

    if not is_admin:
        disabled = {str(c).lower() for c in (guild_config.get("disabled_commands") or [])}
        if cmd in disabled:
            return False, f"The `/{cmd}` command is disabled in this server."

        allowed_channels = {str(c) for c in (guild_config.get("allowed_channel_ids") or [])}
        if allowed_channels and str(channel_id or "") not in allowed_channels:
            return False, "Bot commands are restricted to specific configured channels in this server."

        allowed_roles = {str(r) for r in (guild_config.get("allowed_role_ids") or [])}
        if guild_config.get("mode") == "private" and not allowed_roles:
            return False, "This server is in PRIVATE mode — only administrators or configured allowed roles may use the bot."
        if allowed_roles:
            user_roles = {str(r) for r in (user_role_ids or [])}
            if not (user_roles & allowed_roles):
                return False, "You do not have a permitted role to use PokémonPilot in this server."

    return True, ""


def verify_discord_signature(raw_body, signature_hex, timestamp, public_key_hex):
    """Verify Discord Ed25519 interaction signature if PyNaCl is available."""
    try:
        from nacl.signing import VerifyKey
        from nacl.exceptions import BadSignatureError
    except ImportError:
        return False, "PyNaCl is not installed; install pynacl to verify Discord HTTP interaction signatures."
    try:
        verify_key = VerifyKey(bytes.fromhex(str(public_key_hex)))
        verify_key.verify(str(timestamp).encode("utf-8") + raw_body, bytes.fromhex(str(signature_hex)))
        return True, ""
    except (BadSignatureError, ValueError):
        return False, "Invalid Discord interaction signature."
