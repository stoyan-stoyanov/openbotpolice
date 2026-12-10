"""The model a live check reviews with: its arguments, and a gateway on a ChatGPT sign-in or a
provider's API key. Both are read, never refreshed, written or printed."""

import argparse
import base64
import json
from pathlib import Path

from sensor.providers import PROVIDERS
from sensor.providers.api_keys import KeyFile, MemoryKeys
from sensor.providers.chatgpt import Credentials, CredentialsFile, SignIn, SignInError
from sensor.providers.gateway import ModelGateway

# The model a ChatGPT sign-in is checked with unless another is named.
CHATGPT_MODEL = "gpt-6.1-sol"


class ReadOnlySignIn(SignIn):
    def fresh_credentials(self):
        credentials = self.credentials()
        if credentials is None or credentials.expiring():
            raise SignInError("A current sign-in is needed. This check never refreshes credentials.")
        return credentials


class ReadOnlyFile(CredentialsFile):
    """The app's sign-in file, or the Codex CLI's `~/.codex/auth.json`; never written."""

    def load(self):
        tokens = json.loads(self.path.read_text(encoding="utf-8")).get("tokens")
        if not tokens:
            return super().load()
        claims = tokens["access_token"].split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(claims + "=" * (-len(claims) % 4)))
        return Credentials(
            tokens["access_token"], tokens["refresh_token"], float(claims["exp"]), tokens["account_id"]
        )

    def save(self, credentials):
        raise SignInError("This check never writes the sign-in")


def model_arguments(description: str) -> argparse.Namespace:
    """The command line: which provider and model, and the sign-in or key file to read."""
    parser = argparse.ArgumentParser(description=description)
    keyed = [id for id, provider in PROVIDERS.items() if provider.key]
    parser.add_argument("--provider", choices=("codex", *keyed), default="codex")
    parser.add_argument(
        "--auth-file",
        type=Path,
        help="A ChatGPT sign-in, such as the Codex CLI's ~/.codex/auth.json; read-only",
    )
    parser.add_argument("--key-file", type=Path, help="The app's key file or one like it; read-only")
    parser.add_argument("--model", help=f"Required except for codex, which defaults to {CHATGPT_MODEL}")
    args = parser.parse_args()
    if args.provider == "codex" and not args.auth_file:
        parser.error("--auth-file is required for codex")
    if args.provider != "codex" and not (args.model and args.key_file):
        parser.error("--model and --key-file are required for an API key")
    args.model = args.model or CHATGPT_MODEL
    return args


def review_gateway(args: argparse.Namespace) -> ModelGateway:
    """The gateway for the provider the arguments name, holding only what it needs."""
    if args.provider == "codex":
        return ModelGateway(MemoryKeys(), chatgpt=ReadOnlySignIn(ReadOnlyFile(args.auth_file.expanduser())))
    key = PROVIDERS[args.provider].key
    assert key is not None
    keys = MemoryKeys()
    if not (value := KeyFile(args.key_file.expanduser()).get(key)):
        raise SystemExit(f"No {key} in {args.key_file}")
    keys.set(key, value)
    return ModelGateway(keys)
