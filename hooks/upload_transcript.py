#!/usr/bin/env python3
"""Claude Code Stop hook: upload the session transcript to Blindcheck for claim checking.

Install by adding to .claude/settings.json in the repository:

    {
      "hooks": {
        "Stop": [{"hooks": [{"type": "command", "command": "python3 hooks/upload_transcript.py"}]}]
      }
    }

and setting BLINDCHECK_URL and BLINDCHECK_TRANSCRIPT_KEY (the server's BLINDCHECK_TRANSCRIPT_API_KEY) in the
environment. This key can only upload transcripts; it cannot read hidden tests or post results. Uses only the standard library.
The hook never blocks the agent: any error is printed to stderr and the hook exits 0.
"""

import json
import os
import subprocess
import sys
import urllib.request


def git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=False).stdout.strip()


def repo_slug() -> str:
    url = git("remote", "get-url", "origin")
    url = url.removesuffix(".git")
    for prefix in ("git@github.com:", "https://github.com/", "http://github.com/"):
        if url.startswith(prefix):
            return url[len(prefix):]
    return url.rsplit("/", 2)[-2] + "/" + url.rsplit("/", 1)[-1] if "/" in url else url


def main() -> int:
    server, key = os.environ.get("BLINDCHECK_URL"), os.environ.get("BLINDCHECK_TRANSCRIPT_KEY")
    if not server or not key:
        return 0
    try:
        event = json.load(sys.stdin)
        path = event.get("transcript_path")
        if not path or not os.path.exists(path):
            return 0
        with open(path, encoding="utf-8") as fh:
            transcript = fh.read()
        body = json.dumps({"repo": repo_slug(), "branch": git("rev-parse", "--abbrev-ref", "HEAD"),
                           "transcript": transcript}).encode()
        req = urllib.request.Request(server.rstrip("/") + "/api/transcripts", data=body, method="POST",
                                     headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
        urllib.request.urlopen(req, timeout=15).read()
    except Exception as exc:  # never break the agent's session
        print(f"blindcheck: transcript upload skipped ({exc})", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
