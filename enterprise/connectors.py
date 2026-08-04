"""NightShift enterprise connectors — how background agents reach the org's systems.

stdlib only. Each connector implements notify(title, body); email additionally supports
read_inbox() so triage agents can act on mail. Real integrations: they work as soon as the
org supplies credentials / webhook URLs in connectors.json. A ConsoleConnector is provided
for testing without any external system.

connectors.json (see connectors.example.json):
  {
    "console": {"type": "console"},
    "ops-email": {"type": "email", "host": "smtp.office365.com", "port": 587,
                  "user": "ops@acme.com", "password": "$ENV:NS_SMTP_PASS",
                  "from": "nightshift@acme.com", "to": ["sre@acme.com"],
                  "imap_host": "outlook.office365.com"},
    "ops-teams": {"type": "teams", "webhook": "$ENV:NS_TEAMS_WEBHOOK"},
    "ops-slack": {"type": "slack", "webhook": "$ENV:NS_SLACK_WEBHOOK"}
  }
Secrets: use "$ENV:VAR" to pull from the environment (systemd EnvironmentFile) rather than
committing them.
"""
import json
import os
import smtplib
import ssl
import urllib.request
from email.mime.text import MIMEText
from email.utils import formatdate


def _resolve(v):
    if isinstance(v, str) and v.startswith("$ENV:"):
        return os.environ.get(v[5:], "")
    return v


class Connector:
    def notify(self, title, body):
        raise NotImplementedError


class ConsoleConnector(Connector):
    def __init__(self, cfg):
        pass

    def notify(self, title, body):
        print(f"\n=== [NightShift] {title} ===\n{body}\n", flush=True)
        return True


class EmailConnector(Connector):
    """SMTP send (STARTTLS) + optional IMAP read for triage agents."""
    def __init__(self, cfg):
        self.host = _resolve(cfg["host"])
        self.port = int(cfg.get("port", 587))
        self.user = _resolve(cfg["user"])
        self.password = _resolve(cfg["password"])
        self.sender = _resolve(cfg.get("from", self.user))
        self.to = cfg.get("to", [])
        self.imap_host = _resolve(cfg.get("imap_host", ""))

    def notify(self, title, body):
        msg = MIMEText(body)
        msg["Subject"] = f"[NightShift] {title}"
        msg["From"] = self.sender
        msg["To"] = ", ".join(self.to)
        msg["Date"] = formatdate(localtime=True)
        with smtplib.SMTP(self.host, self.port, timeout=30) as s:
            s.starttls(context=ssl.create_default_context())
            s.login(self.user, self.password)
            s.sendmail(self.sender, self.to, msg.as_string())
        return True

    def read_inbox(self, limit=10):
        """Return [(subject, from, snippet)] of the most recent messages (for triage)."""
        import imaplib
        import email as emod
        out = []
        with imaplib.IMAP4_SSL(self.imap_host) as m:
            m.login(self.user, self.password)
            m.select("INBOX")
            _, data = m.search(None, "ALL")
            ids = data[0].split()[-limit:]
            for i in reversed(ids):
                _, d = m.fetch(i, "(RFC822)")
                msg = emod.message_from_bytes(d[0][1])
                body = ""
                if msg.is_multipart():
                    for p in msg.walk():
                        if p.get_content_type() == "text/plain":
                            body = p.get_payload(decode=True).decode(errors="replace")
                            break
                else:
                    body = msg.get_payload(decode=True).decode(errors="replace")
                out.append((msg.get("Subject", ""), msg.get("From", ""), body[:500]))
        return out


class TeamsConnector(Connector):
    """Microsoft Teams via an Incoming Webhook (MessageCard)."""
    def __init__(self, cfg):
        self.webhook = _resolve(cfg["webhook"])

    def notify(self, title, body):
        card = {"@type": "MessageCard", "@context": "http://schema.org/extensions",
                "summary": title, "themeColor": "0D1117",
                "title": f"NightShift · {title}",
                "text": body.replace("\n", "  \n")}
        req = urllib.request.Request(self.webhook, data=json.dumps(card).encode(),
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=30).read()
        return True


class SlackConnector(Connector):
    def __init__(self, cfg):
        self.webhook = _resolve(cfg["webhook"])

    def notify(self, title, body):
        payload = {"text": f"*NightShift · {title}*\n{body}"}
        req = urllib.request.Request(self.webhook, data=json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=30).read()
        return True


class WebhookConnector(Connector):
    """Generic JSON POST — wire NightShift into ITSM/PagerDuty/n8n/etc."""
    def __init__(self, cfg):
        self.url = _resolve(cfg["url"])

    def notify(self, title, body):
        req = urllib.request.Request(self.url, data=json.dumps({"title": title, "body": body}).encode(),
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=30).read()
        return True


class GitHubConnector(Connector):
    """File the agent's report as a GitHub issue — for DevOps/SWE teams that live in GitHub."""
    def __init__(self, cfg):
        self.repo = _resolve(cfg["repo"])          # "owner/name"
        self.token = _resolve(cfg["token"])
        self.labels = cfg.get("labels", ["nightshift"])
        self.api = _resolve(cfg.get("api", "https://api.github.com"))

    def notify(self, title, body):
        payload = {"title": f"[NightShift] {title}", "body": body, "labels": self.labels}
        req = urllib.request.Request(f"{self.api}/repos/{self.repo}/issues",
                                     data=json.dumps(payload).encode(),
                                     headers={"Authorization": f"Bearer {self.token}",
                                              "Accept": "application/vnd.github+json",
                                              "Content-Type": "application/json",
                                              "User-Agent": "nightshift-os"})
        urllib.request.urlopen(req, timeout=30).read()
        return True


_TYPES = {"console": ConsoleConnector, "email": EmailConnector, "teams": TeamsConnector,
          "slack": SlackConnector, "webhook": WebhookConnector, "github": GitHubConnector}


def load_connectors(path):
    if not os.path.exists(path):
        return {"console": ConsoleConnector({})}
    cfg = json.load(open(path))
    out = {}
    for name, c in cfg.items():
        t = c.get("type")
        if t in _TYPES:
            try:
                out[name] = _TYPES[t](c)
            except Exception as e:  # noqa: BLE001
                print(f"[connectors] skip {name}: {e}", flush=True)
    out.setdefault("console", ConsoleConnector({}))
    return out
