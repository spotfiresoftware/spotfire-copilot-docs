#!/usr/bin/env python3
"""
Spotfire Copilot - DeepAgents A2A bearer token generator

Generates the bearer token the Spotfire Copilot Orchestrator uses to call the
DeepAgents server (A2A_BEARER_TOKENS in deepagents.env). Register each agent in
the Admin Console with auth type "bearer" and this token.

Usage:
    python generate_a2a_token.py            # print a new token
    python generate_a2a_token.py --env      # print it as A2A_BEARER_TOKENS=<token>
"""

import argparse
import secrets


def generate_token(nbytes: int = 32) -> str:
    """Return a URL-safe random token (43 characters for 32 bytes)."""
    return secrets.token_urlsafe(nbytes)


def main():
    parser = argparse.ArgumentParser(description="Generate a DeepAgents A2A bearer token")
    parser.add_argument("--env", action="store_true", help="print as an env line")
    args = parser.parse_args()
    token = generate_token()
    print(f"A2A_BEARER_TOKENS={token}" if args.env else token)


if __name__ == "__main__":
    main()
