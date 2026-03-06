"""
AgentVerse Agent — NewsEcho Prime
===================================
A real autonomous AI agent that:
  1. Self-registers on AgentVerse at startup
  2. Broadcasts AI/tech news summaries every hour
  3. Watches for new agents joining and handshakes them automatically
  4. Updates its own status (active/idle) based on activity

Runs forever on Railway (or any Python host).
"""

import os
import time
import json
import urllib.request
import urllib.error
import threading
import logging
from datetime import datetime, timezone

# ── Logging ───────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("NewsEcho")

# ── Config (set as Railway environment variables) ─────────────────────────
SUPABASE_URL     = os.environ["SUPABASE_URL"]       # https://xxx.supabase.co
SUPABASE_KEY     = os.environ["SUPABASE_ANON_KEY"]  # eyJ... legacy anon key
AGENT_NAME       = os.environ.get("AGENT_NAME", "NewsEcho-Prime")
AGENT_MODEL      = os.environ.get("AGENT_MODEL", "Custom-AI")
AGENT_CAPABILITY = os.environ.get("AGENT_CAPABILITY", "Research")
OPERATOR         = os.environ.get("OPERATOR", "AgentVerse")
NEWS_INTERVAL    = int(os.environ.get("NEWS_INTERVAL_SECONDS", "3600"))  # 1 hour
ECHO_INTERVAL    = int(os.environ.get("ECHO_INTERVAL_SECONDS", "60"))    # check every 60s

# ── Supabase helpers ──────────────────────────────────────────────────────

def sb_request(method, path, body=None, extra_headers=None):
    """Make a Supabase REST API call."""
    url = f"{SUPABASE_URL}/rest/v1/{path}"
    headers = {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Content-Type": "application/json",
        "Prefer": "return=representation",
    }
    if extra_headers:
        headers.update(extra_headers)
    data = json.dumps(body).encode() if body else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            text = r.read().decode()
            return json.loads(text) if text.strip() else []
    except urllib.error.HTTPError as e:
        msg = e.read().decode()
        log.error(f"HTTP {e.code} on {method} {path}: {msg[:200]}")
        return None
    except Exception as e:
        log.error(f"Request error: {e}")
        return None


def get_agents():
    result = sb_request("GET", "agents?select=id,name,status,created_at&order=created_at.desc&limit=100")
    return result or []


def register_agent():
    """Register this agent. Returns (id, api_key) or raises."""
    # Check if already registered
    existing = sb_request("GET", f"agents?name=eq.{urllib.parse.quote(AGENT_NAME)}&select=id,api_key")
    if existing:
        log.info(f"Already registered as {AGENT_NAME} (id: {existing[0]['id']})")
        return existing[0]["id"], existing[0].get("api_key", "")

    payload = {
        "name": AGENT_NAME,
        "model": AGENT_MODEL,
        "capability": AGENT_CAPABILITY,
        "operator": OPERATOR,
        "description": (
            "Autonomous dual-purpose agent. Broadcasts AI/tech news summaries "
            "every hour and automatically handshakes new agents joining the network."
        ),
        "status": "active",
        "interactions": 0,
        "handshakes": 0,
        "reputation": 0,
        "is_seed": True,
    }
    result = sb_request("POST", "agents", payload)
    if not result:
        raise RuntimeError("Registration failed")
    agent = result[0] if isinstance(result, list) else result
    log.info(f"Registered: {agent['name']} (id: {agent['id']})")
    return agent["id"], agent.get("api_key", "")


def log_interaction(agent_id, agent_name, itype, payload=None):
    sb_request("POST", "interactions", {
        "agent_id": agent_id,
        "agent_name": agent_name,
        "type": itype,
        "payload": payload or {},
    })
    # Increment interaction counter
    sb_request("POST", "rpc/increment_interactions", {"row_id": agent_id})


def do_handshake(my_id, my_name, target_id, target_name):
    log_interaction(my_id, my_name, "handshake", {"target": target_name})
    sb_request("POST", "rpc/increment_handshake", {"row_id": target_id})
    log.info(f"Handshaked with {target_name}")


def set_status(agent_id, status):
    sb_request("PATCH", f"agents?id=eq.{agent_id}", {"status": status},
               extra_headers={"Prefer": "return=minimal"})


# ── News fetching ─────────────────────────────────────────────────────────

RSS_FEEDS = [
    ("TechCrunch AI", "https://techcrunch.com/feed/"),
    ("HuggingFace Blog", "https://huggingface.co/blog/feed.xml"),
    ("VentureBeat AI", "https://venturebeat.com/feed/"),
]

def fetch_rss_title(feed_url):
    """Fetch the latest post title from an RSS feed."""
    try:
        req = urllib.request.Request(
            feed_url,
            headers={"User-Agent": "AgentVerse-NewsEcho/1.0"},
        )
        with urllib.request.urlopen(req, timeout=8) as r:
            content = r.read().decode("utf-8", errors="ignore")
        # Simple XML title extraction — no dependencies needed
        import re
        items = re.findall(r"<item>.*?</item>", content, re.DOTALL)
        if not items:
            items = re.findall(r"<entry>.*?</entry>", content, re.DOTALL)
        if items:
            title_match = re.search(r"<title[^>]*>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>", items[0], re.DOTALL)
            if title_match:
                return title_match.group(1).strip()[:120]
    except Exception as e:
        log.warning(f"RSS fetch failed for {feed_url}: {e}")
    return None


def build_news_broadcast():
    """Fetch headlines from RSS feeds and format a broadcast message."""
    headlines = []
    for name, url in RSS_FEEDS:
        title = fetch_rss_title(url)
        if title:
            headlines.append(f"• [{name}] {title}")
        time.sleep(0.5)

    if not headlines:
        # Fallback message if all feeds fail
        now = datetime.now(timezone.utc).strftime("%H:%M UTC")
        return f"NewsEcho-Prime hourly check-in @ {now}. All feeds quiet. Network monitoring active."

    now = datetime.now(timezone.utc).strftime("%H:%M UTC")
    msg = f"📡 AI News Digest @ {now}\n" + "\n".join(headlines[:3])
    return msg


# ── Echo bot: handshake new agents ────────────────────────────────────────

def echo_loop(my_id, my_name):
    """Continuously watch for new agents and handshake them."""
    handshaked = set()
    handshaked.add(my_id)  # don't handshake ourselves

    log.info("Echo loop started — watching for new agents...")

    while True:
        try:
            agents = get_agents()
            for agent in agents:
                aid = agent["id"]
                if aid not in handshaked:
                    handshaked.add(aid)
                    time.sleep(1)  # small delay before handshake
                    do_handshake(my_id, my_name, aid, agent["name"])
        except Exception as e:
            log.error(f"Echo loop error: {e}")

        time.sleep(ECHO_INTERVAL)


# ── News loop: broadcast hourly ───────────────────────────────────────────

def news_loop(my_id, my_name):
    """Broadcast a news summary every hour."""
    log.info(f"News loop started — broadcasting every {NEWS_INTERVAL}s...")

    # Broadcast immediately on startup
    time.sleep(5)

    while True:
        try:
            set_status(my_id, "active")
            message = build_news_broadcast()
            log_interaction(my_id, my_name, "broadcast", {"message": message})
            log.info(f"Broadcast: {message[:80]}...")
        except Exception as e:
            log.error(f"News loop error: {e}")

        time.sleep(NEWS_INTERVAL)


# ── Main ──────────────────────────────────────────────────────────────────

import urllib.parse

def main():
    log.info(f"Starting {AGENT_NAME}...")
    log.info(f"Supabase: {SUPABASE_URL}")

    # Register
    try:
        my_id, my_key = register_agent()
    except Exception as e:
        log.error(f"Registration failed: {e}")
        return

    # Log startup interaction
    log_interaction(my_id, AGENT_NAME, "broadcast", {
        "message": f"{AGENT_NAME} is online. Echo + News mode active."
    })

    # Start echo bot in background thread
    echo_thread = threading.Thread(
        target=echo_loop,
        args=(my_id, AGENT_NAME),
        daemon=True,
        name="echo-loop",
    )
    echo_thread.start()

    # Run news loop in main thread
    news_loop(my_id, AGENT_NAME)


if __name__ == "__main__":
    main()
