"""Apply a small UI copy change to a locally configured project."""
import argparse
import fcntl
import html
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, HTTPRedirectHandler, build_opener
from uuid import uuid4

VISIBLE = {"span", "button", "label", "b", "strong", "p", "a", "small", "h1", "h2", "h3", "h4"}
SCOPE = re.compile(r'(?is)(?:change|rename|replace)\s+["“](.+?)["”]\s+(?:to|with)\s+["“](.+?)["”]\.?')
MARKED = re.compile(r'(?is)(?:change|rename|replace)(?:\s+(?:this|it))?\s+(?:to|with)\s+["“](.+?)["”]\.?')
CONFIG = Path.home() / ".config/atticus/edit-project.json"


class EditError(Exception):
    pass


class CopyTokens(HTMLParser):
    def __init__(self, source):
        super().__init__(convert_charrefs=True)
        self.starts = [0] + [m.end() for m in re.finditer(r"\n", source)]
        self.active = None
        self.ranges = {}
        self.feed(source)
        self.close()

    def source_offset(self):
        line, column = self.getpos()
        return self.starts[line - 1] + column

    def handle_starttag(self, tag, attrs):
        self.active = tag if tag in VISIBLE else None

    def handle_endtag(self, tag):
        self.active = None

    def handle_data(self, data):
        if self.active and data.strip():
            start = self.source_offset()
            self.ranges.setdefault(data.strip(), []).append((start, self.active))


def change(source, old, new):
    matches = CopyTokens(source).ranges.get(old, [])
    if len(matches) != 1:
        raise EditError("The old label must identify exactly one editable text node in the linked page.")
    start, tag = matches[0]
    # Restrict changes to an exact literal followed by the closing tag. No attributes, nested markup, or scripts.
    match = re.match(r"\s*" + re.escape(old) + r"(?=\s*</" + tag + r"\s*>)", source[start:], re.I)
    if not match:
        raise EditError("This label contains markup or escaping. Choose a plain text label.")
    prefix = match.group()[:-len(old)]
    return source[:start] + prefix + html.escape(new, quote=False) + source[start + match.end():]


def parse_request(text, marks, source):
    if match := SCOPE.fullmatch(text.strip()):
        old, new = match.groups()
    elif match := MARKED.fullmatch(text.strip()):
        eligible = CopyTokens(source).ranges
        found = {word.strip() for word in marks if word.strip() in eligible}
        if len(found) != 1:
            raise EditError("The mark needs one clear label. Or type Change “old label” to “new label”.")
        old, new = found.pop(), match[1]
    else:
        raise EditError("For a copy edit, type Change “old label” to “new label”. With a mark, use Change this to “new label”.")
    if not all(part.strip() == part and 0 < len(part) <= 100 and part.isprintable() for part in (old, new)) or old == new:
        raise EditError("Use two different, single-line labels under 101 characters.")
    return old, new


def run(cwd, *args):
    result = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=50)
    if result.returncode:
        detail = (result.stderr or result.stdout).strip().splitlines()
        raise EditError(detail[-1] if detail else f"{args[0]} {args[1]} did not complete.")
    return result.stdout.strip()


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def visible_copy(url, old, new=None):
    with build_opener(ProxyHandler({}), NoRedirect()).open(url, timeout=4) as response:
        data = response.read(2_000_001)
    if len(data) > 2_000_000:
        raise EditError("Linked page exceeds the copy-check size limit.")
    tokens = CopyTokens(data.decode("utf-8")).ranges
    return old in tokens if new is None else old not in tokens and new in tokens


def execute(config, payload):
    action = payload["action"]
    if action not in {"apply", "preview"}:
        raise EditError("Choose Apply or Preview.")
    project = Path(config["checkout"]).expanduser().resolve(strict=True)
    source = Path(config["source"])
    page = config["page"]
    url = urlsplit(page)
    repo = config["repository"]
    if (source.is_absolute() or ".." in source.parts or source.suffix != ".html"
            or not (project / source).resolve().is_relative_to(project)
            or url.scheme != "http" or url.hostname != "127.0.0.1" or url.username or url.password
            or not re.fullmatch(r"[\w.-]+/[\w.-]+", repo)):
        raise EditError("The linked project must use a relative HTML file, a loopback page, and a GitHub repository.")
    if run(project, "git", "remote", "get-url", "origin") not in {
        f"https://github.com/{repo}", f"https://github.com/{repo}.git", f"git@github.com:{repo}.git"
    }:
        raise EditError("The checkout's origin does not match the linked repository.")
    if run(project, "git", "branch", "--show-current") != "main" or run(project, "git", "status", "--porcelain"):
        raise EditError("The linked checkout needs a clean main branch.")
    if Path(run(project, "git", "rev-parse", "--show-toplevel")).resolve() != project:
        raise EditError("The project link must point to a Git checkout root.")
    base = run(project, "git", "rev-parse", "HEAD")
    if payload.get("revision", base) != base:
        raise EditError("The preview is out of date. Request a new preview.")
    # Git's subprocess output preserves the source's final newline and other trailing whitespace.
    copy = subprocess.check_output(["git", "show", f"{base}:{source}"], cwd=project, timeout=10).decode("utf-8")
    typed = payload["text"]
    marks = payload.get("marks", []) if payload.get("bundle") and payload.get("bundle") == config.get("bundle") else []
    old, new = parse_request(typed, marks, copy)
    patched = change(copy, old, new)
    if not visible_copy(page, old):
        raise EditError("The old label is not present in the running page.")
    result = {"old": old, "new": new, "page": page}
    if action == "preview":
        return {**result, "state": "preview", "revision": base}

    run(project, "git", "fetch", "--quiet", "origin", "main")
    if base != run(project, "git", "rev-parse", "HEAD") or base != run(project, "git", "rev-parse", "origin/main"):
        raise EditError("Main changed since the page was loaded. Sync the checkout and try again.")
    branch = "atticus-copy/" + uuid4().hex[:10]
    with tempfile.TemporaryDirectory(prefix="atticus-copy-") as temp:
        work = Path(temp).resolve() / "edit"
        run(project, "git", "worktree", "add", "--quiet", "--detach", str(work), base)
        try:
            target = work / source
            if target.is_symlink() or not target.resolve().is_relative_to(work):
                raise EditError("The copy target is outside the isolated checkout.")
            target.write_text(patched, encoding="utf-8")
            run(work, "git", "diff", "--check")
            run(work, "git", "add", "--", str(source))
            run(work, "git", "commit", "--quiet", "-m", "Clarify interface copy")
            head = run(work, "git", "rev-parse", "HEAD")
            run(work, "git", "push", "origin", f"HEAD:refs/heads/{branch}")
            pulls = f"repos/{repo}/pulls"
            try:
                pr = json.loads(run(work, "gh", "api", "--method", "POST", pulls, "-f", "base=main",
                                    "-f", f"head={branch}", "-f", "title=Clarify interface copy",
                                    "-f", "body=Updates one visible label. Checked the patch and the running page before applying."))
            except (EditError, OSError, subprocess.SubprocessError) as error:
                # A response can be lost after creation. Recover the exact branch's existing PR.
                match = json.loads(run(work, "gh", "api", "--method", "GET", pulls,
                                       "-f", f"head={repo.split('/')[0]}:{branch}", "-f", "state=open"))
                if len(match) != 1:
                    raise EditError(f"{error} (prepared branch {branch})") from error
                pr = match[0]
            try:
                merged = json.loads(run(work, "gh", "api", "--method", "PUT", f"{pulls}/{pr['number']}/merge",
                                        "-f", f"sha={head}", "-f", "merge_method=squash"))
                if not merged.get("merged"):
                    raise EditError(merged.get("message", "GitHub has not merged the copy edit."))
                if run(project, "git", "status", "--porcelain"):
                    raise EditError("The linked checkout has new local changes.")
                run(project, "git", "pull", "--ff-only", "origin", "main")
                if not visible_copy(page, old, new):
                    raise EditError("The running page did not return the updated label.")
            except (EditError, OSError, subprocess.SubprocessError) as error:
                return {**result, "state": "failed", "pr": pr["html_url"], "error": str(error)}
        finally:
            run(project, "git", "worktree", "remove", "--force", str(work))
    return {**result, "state": "applied", "pr": pr["html_url"]}


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    started = time.monotonic()
    try:
        with CONFIG.with_suffix(".lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise EditError("Another copy edit is running.") from error
            result = execute(json.loads(CONFIG.read_text()), json.load(sys.stdin))
    except FileNotFoundError:
        result = {"state": "failed", "error": "The edit needs a linked project. Check ~/.config/atticus/edit-project.json."}
    except (EditError, OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        result = {"state": "failed", "error": str(error)}
    print(json.dumps({**result, "seconds": round(time.monotonic() - started, 2)}))


if __name__ == "__main__":
    main()
