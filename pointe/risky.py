"""The short list of commands Pointe asks about once more: "are you sure?".

`command` reads a shell command an agent wants to run and returns why it is on the list, in fixed words, or None. No
model, no network, no state, and nothing here runs a command.

The list is a short denylist on purpose: everything not on it goes through, so an ordinary command never asks. It checks
common cases and is not a sandbox. What it cannot see: a command inside a script or a Makefile target, inside
`python -c` or SQL, behind an alias, a variable, `xargs` or `find -exec`, downloaded first and run after, or on another
machine (`ssh host "..."`).

Standard library only, and no import of Pointe's: the hook runs this file by itself.
"""

from __future__ import annotations

import os
import re

OUTSIDE = "deletes files outside the project"
WHOLE = "deletes the whole project"
HISTORY = "deletes the project's Git history"
REMOTE = "rewrites or deletes a branch on the remote"
DISCARDS = "discards work that is not committed"
PUBLISHES = "publishes a package"
GITHUB = "deletes it on GitHub"
LIVE = "changes or deletes live infrastructure"
ADMIN = "runs as administrator"
DISK = "erases a disk"
SCRIPT = "runs a script from the internet"
UNREAD = "could not be checked by Pointe"
# Each reads on from "It ": the card and the voice say "Are you sure? It <reason>."
REASONS = (OUTSIDE, WHOLE, HISTORY, REMOTE, DISCARDS, PUBLISHES, GITHUB, LIVE, ADMIN, DISK, SCRIPT, UNREAD)


# The words of the list, for a command that cannot be read.
_LISTED = re.compile(r"push|reset|clean|checkout|restore|switch|publish|upload|delete|terraform|tofu|sudo|doas|mkfs|diskutil"
                     r"|curl|wget|(?<![a-z])(?:rm|dd)(?![a-z])", re.I)


def command(text, cwd: str | None, root: str | None = None) -> str | None:
    """Why this shell command is on the list, or None. `cwd`: the folder the shell stands in. `root`: the session's
    folder, when an earlier `cd` left the shell somewhere else."""
    return _Judge(root or cwd).text(text, cwd) if isinstance(text, str) else None


# ---------- reading the shell's grammar ----------

# A quoted character that would mean something unquoted ('*', "~", '$HOME') is kept as one of these, so that a word
# compares as the program gets it and is never taken for a pattern, the home folder or a variable.
_QUOTED = {ord(c): chr(0xE000 + i) for i, c in enumerate("*?[{~$")}
_UNQUOTED = {ord(v): k for k, v in _QUOTED.items()}
_META = " \t\r\n;&|<>()"
_SUB = "$()"  # what a command substitution leaves in its word: its output is not known here


class _Cmd:
    """One simple command: its words, what is written to its standard input here, and the commands it substitutes."""

    def __init__(self) -> None:
        self.words: list[str] = []
        self.fed: list[str] = []
        self.subs: list[list] = []


class _Parser:
    """The simple commands of a shell text, in order: a list of pipelines (each a list of _Cmd) and "(" / ")" around a
    subshell. Enough of the grammar to tell a command from text that mentions one; ValueError when a quote never ends."""

    def __init__(self, text: str) -> None:
        self.s, self.i, self.waiting = text, 0, []

    def items(self, nested: bool = False) -> list:
        s, out, line, cmd, depth, cases = self.s, [], [], _Cmd(), 0, 0

        def end_line():
            nonlocal line, cmd
            if cmd.words or cmd.fed or cmd.subs:
                line.append(cmd)
            if line:
                out.append(line)
            line, cmd = [], _Cmd()

        while self.i < len(s):
            c, two = s[self.i], s[self.i:self.i + 2]
            if two == "\\\n":
                self.i += 2
            elif c in " \t\r":
                self.i += 1
            elif c == "#":
                end = s.find("\n", self.i)
                self.i = len(s) if end < 0 else end
            elif c == "\n":
                end_line()
                self.i += 1
                self._bodies()
            elif two == "&>":
                self.i += 1
                self._redirect(cmd)
            elif c in ";&" or two == "||":
                end_line()
                arm = re.compile(r";;&?|;&").match(s, self.i)
                self.i += len(arm[0]) if arm else 2 if two in ("&&", "||") else 1
                if arm and cases:
                    self._pattern(cmd)
            elif c == "|":
                if cmd.words or cmd.fed or cmd.subs:
                    line.append(cmd)
                cmd = _Cmd()
                self.i += 2 if two == "|&" else 1
            elif two == "((" and set(cmd.words) <= _RESERVED | {"for"}:
                self.i += 2
                self._arithmetic()
            elif c == "(" and s[self.i - 1] == "=" and cmd.words and _ASSIGNS.fullmatch(cmd.words[-1]):  # a=(x y)
                self.i += 1
                self._skip(cmd, ")")
            elif c == "(" and cmd.words and (empty := re.compile(r"\(\s*\)").match(s, self.i)):  # name() { …: its name
                cmd.words, self.i = [], empty.end()
            elif c == "(":
                end_line()
                out.append("(")
                depth += 1
                self.i += 1
            elif c == ")":
                end_line()
                self.i += 1
                if nested and not depth:
                    return out
                out.append(")")
                depth -= 1
            elif c in "<>":
                self._redirect(cmd)
            else:
                start = self.i
                word = self._word(cmd)
                if not (s[start:self.i].isdigit() and s[self.i:self.i + 1] in ("<", ">")):  # "2>": a file's number
                    cmd.words.append(word)
                    head = [w for w in cmd.words if w not in _RESERVED or w == "esac"]
                    if head == ["[["]:
                        self._skip(cmd, "]]")
                    elif head == ["esac"]:
                        cases = max(0, cases - 1)
                    elif len(head) == 3 and head[0] == "case" and word == "in":
                        end_line()
                        cases += 1
                        self._pattern(cmd)
        if nested:
            raise ValueError("a substitution that never ends")
        end_line()
        return out

    def _skip(self, cmd: _Cmd, end: str) -> None:
        """Past words that are data, to the `end` that closes them: an array, a [[ test ]], the patterns of a case."""
        deep = 0
        while self.i < len(self.s):
            c = self.s[self.i]
            if c in _META:
                self.i += 1
                if c == end and not deep:
                    return
                deep += (c == "(") - (c == ")")
            elif self._word(cmd) == end:
                return
        raise ValueError(f"no {end}")

    def _pattern(self, cmd: _Cmd) -> None:
        """After `case x in`, or after the end of one of its arms: the next arm's patterns, or `esac`, left to be read."""
        self.i = re.compile(r"(?:\s|\\\n|#.*)*").match(self.s, self.i).end()
        if self.i < len(self.s) and not re.compile(r"esac(?!\w)").match(self.s, self.i):
            self.i += self.s[self.i] == "("
            self._skip(cmd, ")")

    def _redirect(self, cmd: _Cmd) -> None:
        s = self.s
        if s.startswith("<<<", self.i):
            self.i += 3
            self._blanks()
            cmd.fed.append(self._word(cmd))
        elif s.startswith("<<", self.i):
            self.i += 2
            tabs = s.startswith("-", self.i)
            self.i += tabs
            self._blanks()
            start = self.i
            word = self._word(_Cmd()).translate(_UNQUOTED)
            raw = s[start:self.i]
            quoted = any(c in raw for c in "'\"\\")
            self.waiting.append((word if quoted else raw, quoted, tabs, cmd))
        elif s[self.i + 1:self.i + 2] == "(":  # <(command)
            self.i += 2
            cmd.subs.append(self.items(nested=True))
            cmd.words.append(_SUB)
        else:
            self.i += 1
            while self.i < len(s) and s[self.i] in "<>&|":
                self.i += 1
            self._blanks()
            self._word(cmd)  # the file

    def _bodies(self) -> None:
        """The here-documents whose commands were on the line that just ended: text, not commands, but for what the shell
        substitutes in one whose delimiter is not quoted."""
        s = self.s
        for delimiter, quoted, tabs, cmd in self.waiting:
            body = []
            while self.i < len(s):
                end = s.find("\n", self.i)
                end = len(s) if end < 0 else end
                row = s[self.i:end]
                row = row.lstrip("\t") if tabs else row
                if row.rstrip("\r") == delimiter:
                    self.i = min(end + 1, len(s))
                    break
                if delimiter and row.startswith(delimiter + ")"):  # $(cat <<EOF … EOF)
                    self.i = end - len(row) + len(delimiter)
                    break
                body.append(row)
                self.i = end + 1
            cmd.fed.append("\n".join(body))
            if not quoted:
                _Parser(cmd.fed[-1])._substituted(cmd)
        self.i = min(self.i, len(s))
        self.waiting = []

    def _substituted(self, cmd: _Cmd) -> None:
        while self.i < len(self.s):
            c = self.s[self.i]
            if c == "`" or self.s.startswith("$(", self.i):
                try:
                    self._dollar(cmd, [])
                except ValueError:
                    return  # the shell stops there too
            else:
                self.i += 2 if c == "\\" else 1

    def _blanks(self) -> None:
        while self.s[self.i:self.i + 1] in (" ", "\t") or self.s.startswith("\\\n", self.i):
            self.i += 1 if self.s[self.i] != "\\" else 2

    def _word(self, cmd: _Cmd) -> str:
        s, out = self.s, []
        while self.i < len(s) and s[self.i] not in _META:
            c = s[self.i]
            if c == "\\":
                if s[self.i + 1:self.i + 2] != "\n":
                    out.append(s[self.i + 1:self.i + 2].translate(_QUOTED))
                self.i += 2
            elif c == "'":
                end = s.index("'", self.i + 1)
                out.append(s[self.i + 1:end].translate(_QUOTED))
                self.i = end + 1
            elif c == '"':
                self.i += 1
                self._double(cmd, out)
            elif c == "$" and s[self.i + 1:self.i + 2] == "'":
                found = re.compile(r"\$'((?:[^'\\]|\\[\s\S])*)'").match(s, self.i)
                if not found:
                    raise ValueError("a quote that never ends")
                out.append(re.sub(r"\\([\s\S])", lambda m: {"n": "\n", "t": "\t"}.get(m[1], m[1]), found[1]).translate(_QUOTED))
                self.i = found.end()
            elif c == "$" and s[self.i + 1:self.i + 2] == '"':
                self.i += 1
            elif c in "$`":
                self._dollar(cmd, out)
            else:
                out.append(c)
                self.i += 1
        return "".join(out)

    def _double(self, cmd: _Cmd, out: list[str]) -> None:
        s = self.s
        while self.i < len(s):
            c = s[self.i]
            if c == '"':
                self.i += 1
                return
            if c == "\\" and s[self.i + 1:self.i + 2] in ("$", "`", '"', "\\", "\n"):
                out.append("" if s[self.i + 1] == "\n" else s[self.i + 1].translate(_QUOTED))
                self.i += 2
            elif c in "$`":
                self._dollar(cmd, out)
            else:
                out.append(c.translate(_QUOTED))
                self.i += 1
        raise ValueError("a quote that never ends")

    def _dollar(self, cmd: _Cmd, out: list[str]) -> None:
        """A variable is kept as ${NAME}; a substituted command is read as a command of its own."""
        s = self.s
        if s[self.i] == "`":
            end = re.compile(r"`((?:[^`\\]|\\[\s\S])*)`").match(s, self.i)
            if not end:
                raise ValueError("a substitution that never ends")
            cmd.subs.append(_Parser(re.sub(r"\\([`\\$])", r"\1", end[1])).items())
            self.i = end.end()
            out.append(_SUB)
        elif s.startswith("$((", self.i):
            self.i += 3
            self._arithmetic()
            out.append(_SUB)
        elif s.startswith("$(", self.i):
            self.i += 2
            waiting, self.waiting = self.waiting, []
            cmd.subs.append(self.items(nested=True))
            self.waiting = waiting
            out.append(_SUB)
        elif s.startswith("${", self.i):
            start, deep = self.i, 0
            while self.i < len(s):
                c = s[self.i]
                if c == "`" or s.startswith("$(", self.i):  # ${X:-$(command)}
                    self._dollar(cmd, [])
                    continue
                self.i += 2 if c == "\\" else 1
                deep += (c == "{") - (c == "}")
                if c == "}" and not deep:
                    out.append(s[start:self.i])
                    return
            raise ValueError("a variable that never ends")
        elif name := re.compile(r"\$(\w+|[@*#?$!-])").match(s, self.i):
            out.append("${" + name[1] + "}")
            self.i = name.end()
        else:
            out.append("$".translate(_QUOTED))
            self.i += 1

    def _arithmetic(self) -> None:
        deep = 2
        while deep and self.i < len(self.s):
            deep += (self.s[self.i] == "(") - (self.s[self.i] == ")")
            self.i += 1
        if deep:
            raise ValueError("arithmetic that never ends")


# ---------- the list ----------

_RESERVED = {"if", "then", "else", "elif", "fi", "do", "done", "while", "until", "!", "{", "}", "esac", "function"}
_ASSIGNS = re.compile(r"[A-Za-z_]\w*(?:\[[^]]*\])?\+?=")
# Programs that run the command after them, and which of their flags take a value.
_RUNNERS = {"command": (), "builtin": (), "exec": ("-a",), "nohup": (), "time": ("-o", "-f"), "nice": ("-n",),
            "env": ("-u", "-C", "--chdir", "--unset"), "timeout": ("-s", "-k"), "gtimeout": ("-s", "-k"), "stdbuf": ("-i", "-o", "-e"),
            "caffeinate": ("-t", "-w"), "setsid": ()}
_SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}
_PYTHON = re.compile(r"python[\d.]*$")
_FETCH = {"curl", "wget"}
_SCRIPT_HERE = {"-", "/dev/stdin"}

_PUSH = ("--force", "--force-with-lease", "--delete", "--mirror")
_PUBLISH = {**dict.fromkeys(("npm", "pnpm", "yarn", "bun", "cargo", "uv", "poetry"), "publish"), "twine": "upload", "gem": "push"}
_GITHUB = {"repo": "delete", "release": "delete"}
_INFRA = {"terraform": ("destroy",), "tofu": ("destroy",), "kubectl": ("delete",)}
_DESTROY = re.compile(r"--?destroy(?:=(?:1|t|T|true|TRUE|True))?")  # Go's flags: one dash or two, and a true value
_ERASES = ("erase", "secureerase", "reformat", "partitiondisk", "deletecontainer", "deletevolume")  # of diskutil
_WHOLE_TREE = {".", "./", ":/", ":/.", "*", ":(top)"}
_GIT_VALUES = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--super-prefix"}
_PACKAGE_VALUES = {"--filter", "-F", "--prefix", "-C", "-w", "--workspace", "--dir", "--registry", "--manifest-path", "--cwd"}
_PUSH_VALUES = {"-o", "--push-option", "--repo", "--receive-pack", "--exec"}
_KUBE_VALUES = {"-n", "--namespace", "--context", "--cluster", "--kubeconfig", "--user", "-s", "--server", "--as", "--token",
                "-v", "--request-timeout"}
_VALUES = {"git": _GIT_VALUES | _PUSH_VALUES, "kubectl": _KUBE_VALUES, "gh": {"-R", "--repo"},
           **dict.fromkeys(_PUBLISH, _PACKAGE_VALUES)}  # flags whose value may be any word, --help too

_HERE = re.compile(r"\$\{(HOME|PWD)(?::?[?+=-][^}]*)?\}")
_PATTERN = re.compile(r"[*?\[{]")
_TEMP = ("/tmp", "/private/tmp", "/var/folders", "/private/var/folders")


def _plain(words: list[str]) -> list[str]:
    """The command itself: no reserved word, no VAR=value, no program that only runs the rest."""
    words = list(words)
    while words:
        if words[0] in _RESERVED or _ASSIGNS.match(words[0]):
            if words.pop(0) == "function":
                del words[:1]  # its name
            continue
        name = os.path.basename(words[0]).lower()  # a Mac's disk finds SUDO too
        if name not in _RUNNERS:
            return [name, *words[1:]]
        words.pop(0)
        while words and words[0].startswith("-") and len(words[0]) > 1:
            flag = words.pop(0)
            if name == "command" and flag in ("-v", "-V"):
                return []  # looks a program up, and runs nothing
            if flag in _RUNNERS[name] and words:
                words.pop(0)
        if name.endswith("timeout") and words:
            words.pop(0)  # how long
    return []


def _subcommand(args: list[str], values: set[str]) -> tuple[str, list[str]]:
    """The first argument that is not a flag or a flag's value, and everything else."""
    i = 0
    while i < len(args):
        if args[i] in values:
            i += 2
        elif args[i].startswith(("-", "+")):
            i += 1
        else:
            return args[i], args[:i] + args[i + 1:]
    return "", args


def _short(args: list[str], letters: str, values: str = "") -> bool:
    """One of these short flags is there, alone or bundled ("-uf"). `values`: short flags whose value ends the bundle."""
    for word in args:
        if word == "--":
            return False
        if re.match(r"-[A-Za-z0-9]", word):
            for letter in word[1:]:
                if letter in letters:
                    return True
                if letter in values:
                    break
    return False


def _long(args: list[str], *flags: str) -> bool:
    """One of these long flags is there, whole or cut short as git takes it ("--forc")."""
    args = args[:args.index("--")] if "--" in args else args
    return any(len(w) > 2 and w.startswith("--") and flag.startswith(w.split("=", 1)[0]) for w in args for flag in flags)


def _without_values(args: list[str], values: set[str]) -> list[str]:
    """`args` without the words that are the value of one of these flags."""
    out, skip = [], False
    for word in args:
        if not skip:
            out.append(word)
        skip = not skip and word in values
    return out


def _helps(program: str, args: list[str]) -> bool:
    """It shows its help and does nothing else: --help (or -help) before `--`, and not a flag's value. rm takes it only
    before its first file: a Mac's rm deletes every word after that one, --help too."""
    args = args[:args.index("--")] if "--" in args else args
    if program == "rm":
        args = args[:next((i for i, w in enumerate(args) if not w.startswith("-")), len(args))]
    return any(w in ("--help", "-help") for w in _without_values(args, _VALUES.get(program, set())))


def _git(args: list[str]) -> str | None:
    sub, rest = _subcommand(args, _GIT_VALUES)
    if sub == "push":
        rest = _without_values(rest, _PUSH_VALUES)
        if _long(rest, "--dry-run") or _short(rest, "n", "o"):
            return None
        if _short(rest, "fd", "o") or _long(rest, *_PUSH):
            return REMOTE
        if "--prune" in rest and any(w in ("--all", "--branches") or "*" in w for w in rest):
            return REMOTE  # deletes each branch there that is not here
        if any(w[:1] == "+" or w[:1] == ":" and len(w) > 1 for w in rest):
            return REMOTE  # "+main" forces it, ":main" deletes it
    elif sub == "reset" and _long(rest, "--hard"):
        return DISCARDS
    elif sub == "clean":
        rest = _without_values(rest, {"-e", "--exclude"})
        if (_long(rest, "--force") or _short(rest, "f", "e")) and not (_long(rest, "--dry-run") or _short(rest, "n", "e")):
            return DISCARDS
    elif sub in ("checkout", "switch") and (_long(rest, "--force", "--discard-changes") or _short(rest, "f", "bBcC")):
        return DISCARDS
    elif sub in ("checkout", "restore") and _long(rest, "--ours", "--theirs"):
        return None  # one side of a conflict, and nothing else
    elif sub == "checkout" and not _short(rest, "bB") and _WHOLE_TREE & set(rest):
        return DISCARDS
    elif sub == "restore" and _WHOLE_TREE & set(_without_values(rest, {"-s", "--source"})):
        if not (_long(rest, "--staged") or _short(rest, "S", "s")) or _long(rest, "--worktree") or _short(rest, "W", "s"):
            return DISCARDS
    return None


def _publishes(program: str, args: list[str]) -> bool:
    if any(w in ("--dry-run", "--dry-run=true") for w in args) or program == "cargo" and _short(args, "n"):
        return False
    if _PYTHON.match(program):
        return args[:3] == ["-m", "twine", "upload"]
    sub, rest = _subcommand(args, _PACKAGE_VALUES - {"-w"} if program == "pnpm" else _PACKAGE_VALUES)  # pnpm's takes none
    if program == "yarn" and sub == "workspace" and rest:  # yarn workspace api publish
        rest = rest[1:]
        sub, rest = _subcommand(rest, _PACKAGE_VALUES)
    if program == "yarn" and sub == "npm":
        sub, rest = _subcommand(rest, _PACKAGE_VALUES)
    return sub == _PUBLISH.get(program)


def _infra(program: str, args: list[str]) -> bool:
    if any(w.startswith("--dry-run") and w != "--dry-run=none" for w in args):
        return False
    sub = _subcommand(args, _KUBE_VALUES if program == "kubectl" else set())[0]
    return sub in _INFRA[program] or program != "kubectl" and sub == "apply" and any(map(_DESTROY.fullmatch, args))


def _under(path: str, folder: str) -> bool:
    return path.startswith(folder.rstrip("/") + "/")


class _Judge:
    def __init__(self, root: str | None) -> None:
        self.home = os.path.realpath(os.path.expanduser("~"))
        self.root = os.path.realpath(root) if root else None
        temp = os.environ.get("TMPDIR") or ""
        own = [temp] if os.path.isabs(temp) and not _under(self.home, temp) and not _under(self.root or "/", temp) else []
        self.temp = {os.path.normpath(p) for p in (*_TEMP, *own)} | {os.path.realpath(p) for p in (*_TEMP, *own)}

    def items(self, items: list, here: str | None) -> str | None:
        """The first reason in these commands, followed in order: a `cd` moves the ones after it, inside its subshell."""
        stack = []
        for item in items:
            if item == "(":
                stack.append(here)
            elif item == ")":
                here = stack.pop() if stack else here
            else:
                for i, cmd in enumerate(item):
                    for sub in cmd.subs:
                        if reason := self.items(sub, here):
                            return reason
                    if reason := self.one(cmd, item[:i], here):
                        return reason
                if len(item) == 1 and (words := _plain(item[0].words)) and words[0] in ("cd", "pushd", "popd"):
                    here = self.moved(words, here)
        return None

    def text(self, text: str, here: str | None) -> str | None:
        """A script given as text: the command itself, and bash -c, eval or a here-document inside it."""
        text = text.translate(_UNQUOTED)
        try:
            return self.items(_Parser(text).items(), here)
        except (ValueError, RecursionError):  # a quote that never ends, or nested past reading
            return UNREAD if _LISTED.search(text) else None

    def one(self, cmd: _Cmd, before: list[_Cmd], here: str | None) -> str | None:
        words = _plain(cmd.words)
        if not words:
            return None
        program, args = words[0], words[1:]
        if program in ("sudo", "doas"):
            return None if program == "sudo" and _asks_sudo(args) else ADMIN
        if program in _SHELLS:
            return self.shell(cmd, args, before, here)
        if program in ("eval", "source", "."):
            if any(_fetches(sub) for sub in cmd.subs):
                return SCRIPT
            return self.text(" ".join(args), here) if program == "eval" else None
        if _helps(program, args):
            return None
        if _PYTHON.match(program):
            if (not args or args[0] == "-") and not cmd.fed and _fetches([before]):
                return SCRIPT
            return PUBLISHES if _publishes(program, args) else None
        if program == "rm":
            return self.rm(args, here)
        args = [w.translate(_UNQUOTED) for w in args]  # only a path's meaning depends on its quotes
        if program == "git":
            return _git(args)
        if program in _PUBLISH:
            return PUBLISHES if _publishes(program, args) else None
        if program == "gh":
            sub, rest = _subcommand(args, {"-R", "--repo"})
            return GITHUB if sub in _GITHUB and _subcommand(rest, {"-R", "--repo"})[0] == _GITHUB[sub] else None
        if program in _INFRA:
            return LIVE if _infra(program, args) else None
        if program == "dd":
            to = next((w[3:] for w in args if w.startswith("of=")), "")
            return DISK if to.startswith("/dev/") and to not in ("/dev/null", "/dev/stdout", "/dev/stderr") else None
        if program == "mkfs" or program.startswith("mkfs."):
            return DISK
        if program == "diskutil":
            verb = "".join(args[1:2] if args[:1] == ["apfs"] else args[:1]).lower()
            return DISK if verb.startswith(_ERASES) else None
        return None

    def shell(self, cmd: _Cmd, args: list[str], before: list[_Cmd], here: str | None) -> str | None:
        """sh, bash, zsh: the script it is given here, or one that comes from the internet. A script file is not read."""
        if any(_fetches(sub) for sub in cmd.subs):
            return SCRIPT  # sh -c "$(curl …)", bash <(curl …)
        i, inline, reads = 0, False, False
        while i < len(args) and args[i][:1] in ("-", "+") and len(args[i]) > 1:
            if args[i] in ("--rcfile", "--init-file"):
                i += 1
            elif not args[i].startswith("--"):
                inline, reads = inline or "c" in args[i], reads or "s" in args[i]
                i += sum(letter in "oO" for letter in args[i])  # each takes the name of an option
            i += 1
        if inline:
            return self.text(args[i], here) if i < len(args) else None
        if i < len(args) and not reads and args[i] not in _SCRIPT_HERE:
            return None
        if not cmd.fed and _fetches([before]):
            return SCRIPT
        for script in cmd.fed or _written(before):
            if reason := self.text(script, here):
                return reason
        return None

    # ---------- rm ----------

    def rm(self, args: list[str], here: str | None) -> str | None:
        flags = args[:args.index("--")] if "--" in args else args
        if not (_short(flags, "rR") or "--recursive" in flags):
            return None
        targets = [w for w in flags if not w.startswith("-")] + args[len(flags) + 1:]
        return next((reason for t in targets if (reason := self.target(t, here))), None)

    def target(self, word: str, here: str | None) -> str | None:
        path, inside = self.resolved(word, here)
        if path is None:
            return None
        real = os.path.realpath(path) if inside or word.endswith(("/", "/.", "..")) or word == "." else \
            os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))
        root = self.root
        if real == root:
            return WHOLE
        if root and real == os.path.join(root, ".git"):
            return HISTORY
        if root and _under(real, root):
            return None
        if real == "/" or _under(self.home, real) or real == self.home or root and _under(root, real):
            return OUTSIDE
        if any(_under(real, t) for t in self.temp):
            return None
        return OUTSIDE if root else None

    def resolved(self, word: str, here: str | None) -> tuple[str | None, bool]:
        """Where a word points, as far as it can be read, and whether it means everything in that folder. (None, …)
        when a variable or a `cd` that cannot be followed decides it."""
        if not word:
            return None, False
        if word.startswith("~"):
            name, _, rest = word.partition("/")
            word = (self.home if name == "~" else os.path.join(os.path.dirname(self.home), name[1:])) + "/" + rest
        elif start := _HERE.match(word):
            base = self.home if start[1] == "HOME" else here
            if base is None:
                return None, False
            word = base + word[start.end():]
        if (at := word.find("$")) >= 0:  # "/work/other/$NAME": something in /work/other
            if "/" not in word[:at]:
                return None, False
            word = word[:at].rpartition("/")[0] + "/\ue010"
        whole = False
        parts = word.split("/")
        if (at := next((i for i, p in enumerate(parts) if _PATTERN.search(p)), None)) is not None:
            last = not any(parts[at + 1:])
            whole = last and "*" in parts[at] and not re.sub(r"[*?.,{}!^\[\]]", "", parts[at])
            word = "/".join(parts[:at] if whole else [*parts[:at], "\ue010"]) or ("/" if word.startswith("/") else ".")
        if not os.path.isabs(word):
            if here is None:
                return None, False
            word = os.path.join(here, word)
        return os.path.normpath(word), whole

    def moved(self, words: list[str], here: str | None) -> str | None:
        """Where a `cd` leads, or None when it cannot be read."""
        to = [w for w in words[1:] if w == "-" or not w.startswith("-")]
        if words[0] == "popd" or to[:1] == ["-"]:
            return None
        if not to:
            return self.home if words[0] == "cd" else None
        if "$" in _HERE.sub("", to[0]) or _PATTERN.search(to[0]):
            return None
        return self.resolved(to[0], here)[0]


def _asks_sudo(args: list[str]) -> bool:
    """`sudo -n true`, `sudo -v`, `sudo -k`: asks whether sudo would work, and does nothing with it."""
    return bool(args) and all(re.fullmatch(r"-[nvkKl]+|true", w) for w in args)


def _fetches(items: list) -> bool:
    return any((_plain(cmd.words) or [""])[0] in _FETCH or any(_fetches(sub) for sub in cmd.subs)
               for item in items if not isinstance(item, str) for cmd in item)


def _written(before: list[_Cmd]) -> list[str]:
    """The text an earlier part of the pipeline writes, where it is here to read: echo, printf, cat <<EOF."""
    out = []
    for cmd in before:
        words = _plain(cmd.words)
        if words[:1] in (["echo"], ["printf"]):
            out += [" ".join(w for w in words[1:] if not re.fullmatch(r"-[neE]+", w))]
        elif words[:1] == ["cat"]:
            out += cmd.fed
    return out
