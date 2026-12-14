"""The environment for a program Pointe starts: its own, without the vendor keys. Standard library only, so a node
(no vendor SDK) and every script can import it. tests/test_child_env.py fails on a spawn that does not use it."""

import os

# vendors.KEY_ENVS: each vendor's variable, Google's second name, and the local text-model server's key
KEY_ENVS = frozenset({"GOOGLE_API_KEY", "GEMINI_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "SONIOX_API_KEY",
                      "ELEVENLABS_API_KEY", "CARTESIA_API_KEY", "DEEPGRAM_API_KEY", "CLAUDE_VOICE_LOCAL_KEY"})


def child_env(**extra: str) -> dict[str, str]:
    """os.environ without KEY_ENVS, plus `extra`. A repo's git config, a hook, a Claude Code fork and its tools run as
    children: none of them needs a key, and any of them may run code a stranger wrote."""
    env = {k: v for k, v in os.environ.items() if k not in KEY_ENVS}
    env.update(extra)
    return env


# Git run on a folder an agent can write to (a diff to show, a branch name, a file list) reads its objects and nothing
# more: none of the repository's own commands run. Its config (.git/config, and any file it includes) is always read,
# and an agent that may only write files can make a `.git` by hand: a file-system monitor, a hooks path, a promisor
# remote that fetches a missing object through `remote.<name>.uploadpack = <command>`, a protocol allowed. Options on
# the command line win over every config file, so each is set here; GIT_ALLOW_PROTOCOL (empty: no protocol at all) wins
# over a repository's protocol.<name>.allow, and GIT_NO_LAZY_FETCH stops the promisor fetch itself. No system or global
# config is read either, so a safe.directory set there does not widen git's ownership check.
GIT_OPTIONS = ("-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "-c", "protocol.allow=never")


def git_argv(*args: str) -> list[str]:
    """`git` with GIT_OPTIONS and `args`. Run it with git_env()."""
    return ["git", *GIT_OPTIONS, *args]


def git_env() -> dict[str, str]:
    """child_env() without the daemon's own GIT_* variables (a GIT_DIR or GIT_CONFIG_PARAMETERS it was started with), and
    with the ones that keep a repository's commands from running (GIT_OPTIONS)."""
    env = {k: v for k, v in child_env().items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="",
               GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0")
    return env
