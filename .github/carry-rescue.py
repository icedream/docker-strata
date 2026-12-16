#!/usr/bin/env python3
"""Model-assisted rescue for patches the deterministic carry could not apply.

The rebase step leaves CONFLICT lines in verdict.txt and a work tree in ./up with
the patches that did apply. For each conflict the model receives the patch, the
upstream diff of the touched files between the old and the new base, and the
current file contents, and returns DROP (the change is already upstream) or a
rewritten patch. MODEL_CHAIN is tried in order: the first model that answers
wins; one that errors falls through to the next. Nothing is trusted: a rewrite
must survive git am -3 and a DROP must pass the reverse-apply check. Afterwards
the whole series is replayed onto the new base in canonical order, because the
variants of build.sh are the first N patches and an appended rewrite would land
in the wrong variant. When the replay is clean the numbered series and the
build.env pins are regenerated exactly as the deterministic path would have.
"""
import json
import os
import re
import subprocess
import sys
import traceback
import urllib.request

UP = "up"
PROVIDER = os.environ.get("CARRY_PROVIDER", "mistral")
# Models tried in order per call; the first that answers wins. The tail entries
# are the availability fallback: a model that errors (quota, auth, unknown id)
# falls through to the next. Each entry carries its own output cap so an
# over-large max_tokens cannot take the fallback down with the primary.
# CARRY_MODEL (space-separated ids) replaces the chain; CARRY_MAX_TOKENS
# overrides every entry's cap.
MODEL_CHAIN = {
    "mistral": [("v4.1-flash-1017", 60000), ("mistral-medium-latest", 32000)],
    "hetzner": [("z-ai/glm-5.3-flash", 8000)],
    "anthropic": [("claude-haiku-5-5", 8000)],
}[PROVIDER]
if os.environ.get("CARRY_MODEL"):
    _cap = int(os.environ.get("CARRY_MAX_TOKENS", 16000))
    MODEL_CHAIN = [(m, _cap) for m in os.environ["CARRY_MODEL"].split()]
elif os.environ.get("CARRY_MAX_TOKENS"):
    _cap = int(os.environ["CARRY_MAX_TOKENS"])
    MODEL_CHAIN = [(m, _cap) for m, _ in MODEL_CHAIN]
API = os.environ.get("CARRY_API_URL") or {
    "mistral": "https://api.mistral.ai/v1/chat/completions",
    "hetzner": "https://inference.hetzner.com/v1/chat/completions",
    "anthropic": "https://api.anthropic.com/v1/messages",
}[PROVIDER]
TIMEOUT_S = int(os.environ.get("CARRY_TIMEOUT_S", 300))
# Per-file and per-diff ceilings for what the model sees; larger files truncate
# from the top. The chain's head model reads files whole at these sizes; a
# fallback model that cannot hold the prompt errors out and the attempt fails
# visibly rather than degrading silently.
CONTENT_CAP = 150000  # per file
DIFF_CAP = 100000


def git(*args, check=True):
    p = subprocess.run(("git", "-C", UP) + args, capture_output=True, text=True)
    if check and p.returncode != 0:
        raise RuntimeError(p.stderr.strip() or p.stdout.strip())
    return p


def patch_files(text):
    return re.findall(r"^diff --git a/(\S+) b/\S+", text, re.M)


def trailer_of(text):
    m = re.findall(r"^Upstream-PR: .*$", text, re.M)
    return m[-1] if m else None


def per_file(text):
    """{path: (added, removed, [added lines], [removed lines])} from the patch's diff body."""
    out, cur = {}, None
    for line in text.splitlines():
        m = re.match(r"^diff --git a/(\S+) b/", line)
        if m:
            cur = m.group(1)
            out.setdefault(cur, [0, 0, [], []])
            continue
        if cur is None:
            continue
        if line.startswith("+++") or line.startswith("---"):
            continue
        if line.startswith("+"):
            out[cur][0] += 1
            out[cur][2].append(line[1:])
        elif line.startswith("-"):
            out[cur][1] += 1
            out[cur][3].append(line[1:])
    return out


def validate_rewrite(original, candidate, new_sha):
    """A rewrite may move context and renumber lines. It may not lose the patch's work.

    git am -3 accepts a rewrite that dropped a hunk outright, which is how a build knob
    disappeared from a recipe while its consumer stayed behind. Every line the original
    adds must appear in the candidate or already sit in the upstream base, and every
    line the original removes must be removed by the candidate or already be gone from
    the base. A dropped line that is already upstream is not lost work, so the check
    follows line content, not hunk counts. Returns "" when the candidate keeps the work,
    or a reason to reject it.
    """
    old, new = per_file(original), per_file(candidate)
    for path, (_, _, added, removed) in old.items():
        _, _, cadded, cremoved = new.get(path, (0, 0, [], []))
        kept, undone = set(cadded), set(cremoved)
        upstream = git("show", f"{new_sha}:{path}", check=False)
        upstream = upstream.stdout if upstream.returncode == 0 else ""
        for line in added:
            if line.strip() and line not in kept and line not in upstream:
                return f"{path}: added line lost: {line.strip()[:80]}"
        for line in removed:
            if line.strip() and line not in undone and line in upstream:
                return f"{path}: removal lost, line still in the base: {line.strip()[:80]}"
    return ""


def norm(text):
    text = re.sub(r"\[PATCH( [0-9]+/[0-9]+)?\]", "[PATCH]", text)
    return "\n".join(
        l for l in text.splitlines() if not re.match(r"^(From [0-9a-f]{7,} |index )", l)
    )


def _chat_once(model, max_tokens, system, prompt):
    if PROVIDER == "anthropic":
        body = {
            "model": model,
            "max_tokens": max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": prompt}],
        }
        headers = {
            "content-type": "application/json",
            "x-api-key": os.environ["CARRY_API_KEY"],
            "anthropic-version": "2023-06-01",
        }
        extract = lambda d: "".join(b.get("text", "") for b in d["content"])
    else:
        body = {
            "model": model,
            "max_tokens": max_tokens,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
        }
        headers = {
            "content-type": "application/json",
            "authorization": "Bearer " + os.environ["CARRY_API_KEY"],
        }
        extract = lambda d: d["choices"][0]["message"]["content"]
    req = urllib.request.Request(API, data=json.dumps(body).encode(), headers=headers)
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
        return extract(json.loads(r.read()))


def call_model(prompt, attempt_note=""):
    system = (
        "You rebase git format-patch files onto a newer upstream base. "
        "Output DROP if the patch's change is already contained upstream. "
        "Otherwise output the full corrected patch between PATCH_BEGIN and PATCH_END, "
        "keeping the original From:, Date:, Subject:, and trailer lines intact and "
        "only fixing context/hunk line numbers. No prose."
    ) + attempt_note
    errors = []
    for model, max_tokens in MODEL_CHAIN:
        try:
            return _chat_once(model, max_tokens, system, prompt)
        except Exception as e:
            errors.append(f"{model}: {type(e).__name__}: {e}")
            print(f"rescue model failed: {model}: {type(e).__name__}: {e}")
    raise RuntimeError("every model in the chain failed: " + "; ".join(errors))


def build_prompt(text, old_sha, new_sha):
    files = patch_files(text)
    parts = ["### patch\n" + text]
    diff = git("diff", f"{old_sha}..{new_sha}", "--", *files, check=False).stdout
    if len(diff) > DIFF_CAP:
        diff = diff[:DIFF_CAP] + "\n[truncated]"
    parts.append("### upstream diff for the touched files\n" + diff)
    for f in files:
        cur = git("show", f"HEAD:{f}", check=False)
        if cur.returncode == 0:
            body = cur.stdout
            if len(body) > CONTENT_CAP:
                body = body[:CONTENT_CAP] + "\n[truncated]"
            parts.append(f"### current content of {f}\n{body}")
    return "\n\n".join(parts)


def try_am(path):
    r = git("am", "-3", path, check=False)
    if r.returncode != 0:
        git("am", "--abort", check=False)
    return r


def am_error(r):
    for line in (r.stderr or "").splitlines():
        if line.startswith("error:"):
            return line
    return ((r.stderr or r.stdout or "").strip() or "git am gave no output")[:200]


def main():
    if not os.environ.get("CARRY_API_KEY"):
        print("rescue: CARRY_API_KEY not set; skipping the model")
        sys.exit(0)  # no rescue configured; the conflict report path stands
    old_sha = os.environ["OLD_SHA"]
    new_sha = os.environ["NEW_SHA"]
    conflicts = [
        line.split("CONFLICT: ", 1)[1].strip()
        for line in open("verdict.txt")
        if line.startswith("CONFLICT: ")
    ]
    print("rescue: conflicting: " + ", ".join(conflicts))
    notes = []
    rewritten = {}
    for name in conflicts:
        path = os.path.join(os.getcwd(), "patches", name)
        text = open(path).read()
        trailer = trailer_of(text)
        prompt = build_prompt(text, old_sha, new_sha)
        failure = ""
        for attempt in (1, 2):
            try:
                reply = call_model(prompt, f"\nLast attempt failed: {failure}" if failure else "")
            except Exception as e:
                failure = f"model call failed: {type(e).__name__}: {e}"
                print(f"{name}: attempt {attempt}: {failure}")
                traceback.print_exc()
                continue
            if reply.strip().upper().startswith("DROP"):
                if git("apply", "--reverse", "--check", path, check=False).returncode == 0:
                    lines = [
                        f"dropped: {name} (already upstream, model-verified)"
                        if l.startswith(f"CONFLICT: {name}") else l
                        for l in open("verdict.txt").read().splitlines()
                    ]
                    open("verdict.txt", "w").write("\n".join(lines) + "\n")
                    notes.append(f"{name} dropped as already upstream")
                    print(f"{name}: DROP verified by the reverse-apply check")
                    break
                failure = "DROP rejected: reverse-apply check failed"
                print(f"{name}: attempt {attempt}: {failure}")
                continue
            m = re.search(r"PATCH_BEGIN\s*\n(.*?)\n\s*PATCH_END", reply, re.S)
            if not m:
                failure = "no PATCH_BEGIN/PATCH_END in reply"
                print(f"{name}: attempt {attempt}: {failure}")
                continue
            problem = validate_rewrite(text, m.group(1), new_sha)
            if problem:
                failure = f"rewrite rejected: {problem}"
                print(f"{name}: attempt {attempt}: {failure}")
                continue
            open("/tmp/candidate.patch", "w").write(m.group(1) + "\n")
            r = try_am("/tmp/candidate.patch")
            if r.returncode == 0:
                fixed = f"/tmp/fixed-{name}"
                open(fixed, "w").write(m.group(1) + "\n")
                rewritten[name] = (fixed, trailer)
                notes.append(f"{name} rewritten")
                print(f"{name}: rewrite applied with git am -3")
                break
            failure = f"candidate did not apply: {am_error(r)}"
            print(f"{name}: attempt {attempt}: {failure}")
    if rewritten:
        lines = [
            f"carried: {name} (rewritten)" if l.startswith(f"CONFLICT: {name}") else l
            for l in open("verdict.txt").read().splitlines()
        ]
        open("verdict.txt", "w").write("\n".join(lines) + "\n")
    if not notes:
        print("rescue: nothing survived verification; the carry stays conflicted")
        sys.exit(0)
    if any(l.startswith("CONFLICT: ") for l in open("verdict.txt").read().splitlines()):
        print("rescue: some conflicts remain; not committing a partial carry")
        sys.exit(0)

    # replay the full series in canonical order on top of the new base
    git("reset", "--hard", new_sha)
    git("clean", "-fd")
    for l in open("verdict.txt").read().splitlines():
        if l.startswith("dropped:"):
            continue
        name = re.sub(r" \(rewritten\)$", "", l.split(": ", 1)[1])
        src, trailer = rewritten.get(name, (os.path.join(os.getcwd(), "patches", name), None))
        if try_am(src).returncode != 0:
            lines = [
                f"CONFLICT: {name}" if name in ln else ln
                for ln in open("verdict.txt").read().splitlines()
            ]
            open("verdict.txt", "w").write("\n".join(lines) + "\n")
            print(f"replay failed for {name}", file=sys.stderr)
            sys.exit(0)
        if trailer and trailer not in git("log", "-1", "--format=%B").stdout:
            msg = git("log", "-1", "--format=%B").stdout.rstrip("\n") + "\n\n" + trailer + "\n"
            git("commit", "-q", "--amend", "-m", msg)

    # regeneration: keep each original patch when the regenerated one differs only in
    # base hashes; a content change lands under the original file name
    tmp = os.environ.get("TMPDIR", "/tmp") + "/carry-regen"
    os.makedirs(tmp, exist_ok=True)
    git("format-patch", f"{new_sha}..HEAD", "-o", tmp)
    new = sorted(os.path.join(tmp, p) for p in os.listdir(tmp) if p.endswith(".patch"))
    old = sorted(os.path.join("patches", p) for p in os.listdir("patches") if p.endswith(".patch"))
    if len(new) != len(old):
        for p in old:
            os.remove(p)
        for p in new:
            os.rename(p, os.path.join("patches", os.path.basename(p)))
    else:
        for n, o in zip(new, old):
            if norm(open(n).read()) != norm(open(o).read()):
                os.rename(n, o)
    env = open("build.env").read().splitlines()
    env = [f"UPSTREAM_SHA={new_sha}" if l.startswith("UPSTREAM_SHA=") else l for l in env]
    new_release = os.environ.get("NEW_RELEASE", "")
    if os.environ.get("BUMP_RELEASE") and new_release:
        env = [
            f"UPSTREAM_RELEASE={new_release}" if l.startswith("UPSTREAM_RELEASE=") else l
            for l in env
        ]
    open("build.env", "w").write("\n".join(env) + "\n")

    if os.path.exists("carry.md"):
        with open("carry.md", "a") as f:
            f.write("\n**Rescued by model:** " + "; ".join(notes) + "\n")
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a") as f:
            f.write("resolved=1\n")


if __name__ == "__main__":
    main()
