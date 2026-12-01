"""Validate production topology with nonfunctional fixture credentials; never deploy."""

import json
import os
import subprocess

env = {
    **os.environ,
    "POSTGRES_PASSWORD": "config-check-only",
    "SLOTWISE_DATABASE_URL": "postgresql+asyncpg://slotwise:config-check-only@postgres/slotwise",
    "SLOTWISE_PUBLIC_URL": "https://slotwise.example",
    "SLOTWISE_TRUSTED_ORIGINS": '["https://slotwise.example"]',
    "SLOTWISE_MAIL_SECRET": "configuration-validation-only-not-a-live-secret",
    "SLOTWISE_SMTP_HOST": "smtp.example",
    "SLOTWISE_SMTP_USERNAME": "fixture",
    "SLOTWISE_SMTP_PASSWORD": "fixture",
    "SLOTWISE_MAIL_FROM": "SlotWise <demo@slotwise.example>",
}
result = subprocess.run(
    [
        "docker",
        "compose",
        "-f",
        "docker-compose.production.yml",
        "config",
        "--format",
        "json",
    ],
    check=True,
    capture_output=True,
    text=True,
    env=env,
)
services = json.loads(result.stdout)["services"]
assert "mailpit" not in services and "test" not in services
for name in ("postgres", "redis", "backend", "worker", "beat", "migrate"):
    assert not services[name].get("ports"), name
for name in ("backend", "worker", "beat", "migrate"):
    assert services[name]["environment"]["SLOTWISE_ENVIRONMENT"] == "production"
    assert services[name]["environment"]["SLOTWISE_SMTP_STARTTLS"] == "true"
assert services["frontend"]["ports"][0]["host_ip"] == "127.0.0.1"
print(
    "Production Compose validated: required settings, private dependencies, loopback ingress."
)
