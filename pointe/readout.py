"""What a spoken yes approves: a shell command in short form, or nothing.

An allowlist, by design. Bash is too rich to describe by listing what is dangerous (a review found 13 ways around that):
here only known programs, with known flags, in plain pipelines, are said. Anything else is approved in the terminal.
Said: every program, every file written, every redirect target, every URL, and the flags that change what is lost.
Dropped: flags that only change output, and paths shortened to their name when they sit plainly inside the project.
"""

import ast
import glob
import os
import re
from urllib.parse import urlparse
import shlex
import unicodedata

WORDS = 25  # about ten seconds of speech

# program -> (flags that are dropped, flags that are said, flags whose value is said, flags whose value is dropped)
_GREP_SAFE = set("-n -i -l -L -c -v -w -x -o -h -H -s -q -E -F -r -R -I -m -A -B -C --color=never".split())
_PROGRAMS: dict[str, tuple[set, set, set, set]] = {
    "ls": (set("-l -a -la -al -lh -lah -1 -R -t -S -d -F -h".split()), set(), set(), set()),
    "cat": (set("-n -A -b -e -s -t -v".split()), set(), set(), set()),
    "head": (set(), set(), set(), set("-n -c".split())),
    "tail": (set("-f".split()), set(), set(), set("-n -c".split())),
    "wc": (set("-l -w -c -m".split()), set(), set(), set()),
    "tee": (set(), set("-a".split()), set(), set()),  # every file it writes is said; -a (it adds, not replaces) too
    "grep": (_GREP_SAFE, set(), set(), set("-e -m -A -B -C --include --exclude --exclude-dir".split())),
    "rg": (set("-n -i -l -c -v -w -F -S --hidden -uu -u --files".split()), set(), set(), set("-g -t -e -A -B -C --glob --type".split())),
    "pwd": (set(), set(), set(), set()),
    "cd": (set(), set(), set(), set()),
    "echo": (set("-n".split()), set(), set(), set()),
    "mkdir": (set("-p".split()), set(), set(), set()),
    "touch": (set(), set(), set(), set()),
    "rm": (set(), set("-r -R -f -rf -fr -Rf -fR -d -i".split()), set(), set()),
    "rmdir": (set(), set(), set(), set()),
    "cp": (set("-p".split()), set("-r -R -f -rf -a -n".split()), set(), set()),
    "mv": (set(), set("-f -n".split()), set(), set()),
    "sort": (set("-u -n -r -k".split()), set(), set(), set()),
    "uniq": (set("-c".split()), set(), set(), set()),
    "diff": (set("-u -r -q".split()), set(), set(), set()),
    "which": (set(), set(), set(), set()),
    "make": (set(), set(), set(), set()),
    "pytest": (set("-q -x -v -s --tb=short --tb=no -vv".split()), set(), set(), set("-k -m".split())),
    "unittest": (set("-q -v -f -b -c --locals --quiet --verbose --failfast --buffer".split()), set(),
                 set("-s -t -p --start-directory --top-level-directory --pattern".split()), set("-k".split())),
    "go": (set("-v -race".split()), set(), set(), set("-run".split())),
    "cargo": (set("--release -q".split()), set(), set(), set()),
    "sleep": (set(), set(), set(), set()),
    "date": (set(), set(), set(), set()),
    "curl": (set("-s -S -f -L -sS -fsSL -sSL -I -i -v".split()), set("-X --data -d".split()), set("-o -O --output".split()), set()),  # -H can read a file (@file): unknown, so refused
    "du": (set("-s -h -sh -hs -a -c -k -m -x".split()), set(), set(), set("-d".split())),
    "chmod": (set(), set("-R".split()), set(), set()),  # the mode is said, as every positional is
    "ln": (set(), set("-s -f -sf -fs".split()), set(), set()),
    "py_compile": (set(), set(), set(), set()),  # python3 -m py_compile: each file it compiles is said
    "sh": (set(), set(), set(), set()), "bash": (set(), set(), set(), set()),  # a script file, said; no flag (-c runs text)
}
_POSITIONALS = {"sh": (1, 99), "bash": (1, 99), "ln": (2, 2), "chmod": (2, 99)}  # how many each needs, at least and at most
_SUBCOMMANDS = {
    "git": {"status", "diff", "log", "show", "add", "commit", "push", "pull", "fetch", "checkout", "switch", "branch",
            "restore", "stash", "rebase", "merge", "reset", "clean", "rm", "mv", "tag", "blame", "rev-parse", "grep",
            "check-ignore", "ls-files"},
    "npm": {"test", "run", "install", "ci", "ls"}, "pnpm": {"test", "run", "install", "ls"}, "yarn": {"test", "run", "install"},
    "go": {"test", "build", "vet"}, "cargo": {"test", "build", "check", "clippy"},
    "gh": {"pr", "run", "issue"}, "kubectl": {"get", "describe", "logs"},
}
_GIT_QUIET = set("-q --oneline --stat -p --name-only --name-status --short -s -b --cached --staged --graph --decorate "
                 "--porcelain --no-pager".split())  # only change what is printed
_GIT_QUIET_BY_SUB = {"log": {"-n", "--format", "--pretty", "--author", "--since", "--until"}, "show": {"--format", "--pretty"},
                     "commit": {"-m"}, "tag": {"-m"}, "grep": {"-e"}}  # flags whose value is dropped, for that subcommand only
_GIT_LISTING_BY_SUB = {  # flags that only change what is printed or matched, for that subcommand only; git grep -O runs a program
    "grep": set("-n -i -I -l -L -w -E -F -c -h -H -q -v -o --cached --untracked --line-number --ignore-case --count "
                "--files-with-matches --word-regexp".split()),
    "check-ignore": set("-v --verbose -n --non-matching -q".split()),
    "ls-files": set("-m -o -d -c -s --others --modified --deleted --cached --stage --exclude-standard".split()),
    "branch": set("-a -r -v -vv --list --all --show-current".split()),
}
_GIT_SAID_BY_SUB = {
    "commit": {"-a", "-n", "--no-verify", "--amend", "--all"},
    "push": {"--force", "-f", "--force-with-lease", "--all", "--mirror", "--tags", "--delete", "-d", "--no-verify", "-u",
             "--set-upstream", "--prune"},
    "branch": {"-d", "-D", "-m", "-M", "-f", "--force", "--delete"},
    "reset": {"--hard", "--soft", "--mixed"}, "clean": {"-f", "-d", "-x", "-X", "-n", "--force"},
    "checkout": {"-f", "--force", "-b", "-B"}, "switch": {"-c", "-C", "-f", "--force", "--discard-changes"},
    "stash": set(), "rebase": {"--onto", "-i", "-s"}, "merge": {"--no-verify", "--squash", "-s"}, "add": {"-A", "--all", "-f", "-u"},
    "rm": {"-r", "-f", "--cached"}, "restore": {"--staged", "--source", "-s", "--worktree"}, "tag": {"-d", "-f"},
    "pull": {"--rebase", "--force", "-s"}, "fetch": {"--prune", "--force", "--all"},
}
_GIT_REMOTE = {"push", "pull", "fetch"}  # their arguments name remotes and refs: said whole, never shortened
_URL_PATH = 60  # a URL's path longer than this is not read out: it is said whole or not at all
_SAFE_VARIABLES = {"CI", "NODE_ENV", "DEBUG", "TZ", "LANG", "LC_ALL", "NO_COLOR", "FORCE_COLOR", "TERM",
                   "PYTHONDONTWRITEBYTECODE"}
_JOIN = {"|": "into", "&&": "then", ";": "then", "||": "or else"}
_REDIRECT = {">": "writing to", ">>": "appending to", "<": "reading"}
_WORD = re.compile(r"~?[\w@%+=:,./-]+")  # a literal word: no glob, brace, quote, variable or substitution
_QUIET = re.compile(r"\s+2>\s*/dev/null|\s+2>&1(?=\s|$|[;|&])")
# Showing only the end or the start of the output changes nothing: "pytest -q 2>&1 | tail -15" is said "pytest".
_TRIM = re.compile(r"\s*\|\s*(?:tail|head)(?:\s+-n\s*\d+|\s+-\d+)?(?=\s*(?:$|&&|;|\|\|))")


MASK = "••••••"
_SECRET_SHAPES = [
    re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|\Z)"),
    re.compile(r"\b(?:sk|rk|pk)[-_](?:live|test|ant|proj|or)?[-_]?[A-Za-z0-9_-]{12,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b|\bgithub_pat_\w{20,}"),
    re.compile(r"\bxox[abprs]-[\w-]{10,}"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{30,}"),
    re.compile(r"\beyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{8,}"),
    re.compile(r"\bglpat-[\w-]{16,}"),
    re.compile(r"(?i)\bbearer\s+[\w.~+/=-]{6,}"),
]
_URL_PASSWORD = re.compile(r"(://[^:/\s@]+:)([^@\s/]+)(@)")
_NAMED = (r"[\w.-]*(?:secret|token|passw(?:or)?d|pwd|api[_-]?key|apikey|access[_-]?key|private[_-]?key|auth[_-]?key|"
          r"credential|client[_-]?secret|[_-]key)[\w.-]*")
_ASSIGNED_QUOTED = re.compile(rf"(?i)(\b{_NAMED}\b[\"']?\s*(?:[:=]|=>|:=)\s*)([\"'])([^\"'\n]{{4,}})\2")
_ASSIGNED_ENV = re.compile(rf"(?im)^(\s*(?:export\s+)?{_NAMED}\s*=\s*)([^\s\"'#]{{4,}})")
_ASSIGNED_INLINE = re.compile(rf"(?i)(\b{_NAMED}=)([^\s\"';|&]{{4,}})")
# Unquoted, anywhere in a line, spaces allowed around the separator: "password: hunter2", "Secret= abc123".
_ASSIGNED_BARE = re.compile(rf"(?i)(\b{_NAMED}[ \t]*(?:=>|:=|[:=])[ \t]*)([^\s\"'#,;|&]{{4,}})")
# Said or written in words: "my password is hunter22x", "הסיסמה היא Kite-4412". Only a value with a digit, so "the token
# is expired" stays readable.
_SPOKEN_VALUE = re.compile(r"(?i)((?<!\w)(?:password|passcode|passphrase|secret|token|api key|ה?סיסמ[הא])"
                           r"\s*(?:is|was|:|=|היא|הוא|זה)?\s*)((?=[^\s\"']*\d)[^\s\"']{4,})")
_FLAG_VALUE = re.compile(r"(?i)(--?(?:token|password|passwd|secret|api-?key|key)[= ])([^\s\"']{4,})")

# The approval card another machine is sent (node.card_mask): the high-precision rules, but a secret's value is hidden
# to the end of its shell word, through quotes, substitutions and every shell character, so no part of it crosses. The
# request is then masked, and only a no counts from the other side (node.recheck); the card says a part is hidden. No
# rule crosses a line break, and every repeat is possessive, so a long input costs linear time.
_SAME_LINE = r"[^\S\n]"
_NEXT_LINE = rf"{_SAME_LINE}*+(?:\n{_SAME_LINE}*+)?+"  # a value may sit on the line after its name, never further
# A shell word: quoted parts (with their escapes), an escaped character, and everything up to a space, a tab or a line
# break. A substitution or a parenthesis takes the rest of the line: what it holds cannot be told apart from the value.
_CARD_WORD = (r"""(?:"(?:[^"\\\n]|\\.)*+"|\$'(?:[^'\\\n]|\\.)*+'|'[^'\n]*+'|`[^`\n]*+`|\$\{[^}\n]*+\}?+"""
              r"""|\$?\([^\n]*+|\\[^\n]|[^ \t\r\n"'`]|["'`][^\n]*+)++""")
# A secret-like name, matched once at the start of its run of name characters and never backtracked into, so a long
# run costs linear time (the transcript rules' `\b{_NAMED}\b` does not).
_CARD_NAMED = (r"(?<![\w.-])(?>" + _NAMED.replace(r"[\w.-]*(?:", r"[\w.-]*?(?:", 1).removesuffix(r"[\w.-]*")
               + r"[\w.-]*+)")
_SHELL = set("`$()<>;|&\\{}*?~[]!\"'")


def _card_value(m: re.Match) -> str:
    """A secret name's value, as the card shows it: masked whole when it is one (4 characters or more, or any shell
    character in it), kept when it is too short to be one or only empty quotes."""
    word = m.group(2)
    secret = word.strip("\"'`") and (len(word) >= 4 or any(c in _SHELL for c in word))
    return m.group(1) + (MASK if secret else word)


_CARD_SHAPES = _SECRET_SHAPES[1:-1]
_KEY_BEGIN = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")
_KEY_END = re.compile(r"-----END [A-Z0-9 ]*PRIVATE KEY-----")
_KEY_BREAK = r"(?:[ \t]*\r?\n[ \t]*|\\+(?:r\\+)?n)"  # a line break in the text, or written as \n, \r\n or \\n
_KEY_LINES = re.compile(rf"[A-Za-z0-9+/=]*+(?:{_KEY_BREAK}(?:[A-Za-z0-9+/=]++(?=[ \t]*+(?:\r?\n|\\|\Z))|[\w-]+: [^\n\\]*|(?={_KEY_BREAK})))*+")


def card_keys(text: str) -> str:
    """Private-key blocks masked for the card. One with its END line is masked whole, as everywhere. One with none ends
    at the first line that is not base64, a header (`Proc-Type: …`) or blank: what follows is the command's again. One
    pass: an END that is not there is looked for once."""
    out, at, end = [], 0, None
    for begin in _KEY_BEGIN.finditer(text):
        if begin.start() < at:
            continue
        if end is None or (end and end.start() < begin.end()):
            end = _KEY_END.search(text, begin.end()) or False
        stop = end.end() if end else _KEY_LINES.match(text, begin.end()).end()
        out += [text[at:begin.start()], MASK]
        at = stop
    return "".join(out) + text[at:]


_CARD_URL_PASSWORD = re.compile(r"(://[^:/\s@]+:)([^@\s/]++)(?=@)")
# A bearer token: to the end of its word, on its line or the next; not a home path (`cat bearer ~/.ssh/id_rsa`).
_CARD_BEARER = re.compile(rf"(?i)(\bbearer(?:[ \t]++|[ \t]*+\n[ \t]*+))(?!~/)(?=[\w.~+/=-]{{6}})({_CARD_WORD})")
_CARD_QUOTED = re.compile(rf"(?i)({_CARD_NAMED}[\"']?{_SAME_LINE}*+(?:[:=]|=>|:=){_NEXT_LINE})(?=[\"'])({_CARD_WORD})")
_CARD_ENV = re.compile(rf"(?im)^({_SAME_LINE}*+(?:export{_SAME_LINE}++)?{_CARD_NAMED}{_SAME_LINE}*+={_NEXT_LINE})({_CARD_WORD})")
_CARD_INLINE = re.compile(rf"(?i)({_CARD_NAMED}=)({_CARD_WORD})")
_SECRET_KEY = re.compile(rf"(?i)^{_NAMED}$")


def _live_values() -> list[str]:
    """The values of this machine's own secrets, wherever they appear."""
    try:
        from pointe import vendors
        names, held = set(vendors.KEY_ENVS), vendors.known_keys()  # held: the Keychain's, which os.environ never sees
    except Exception:
        names, held = set(), []
    names |= {k for k in os.environ if re.search(r"KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL", k, re.I)}
    values = {os.environ.get(k, "") for k in names} | set(held)
    return sorted({v for v in values if len(v) >= 8}, key=len, reverse=True)


def mask(text: str) -> str:
    """Secret-looking values replaced. Errs on the side of hiding: a masked string in code costs nothing."""
    if not text:
        return text
    for value in _live_values():
        text = text.replace(value, MASK)
    for shape in _SECRET_SHAPES:
        text = shape.sub(MASK, text)
    text = _URL_PASSWORD.sub(lambda m: m.group(1) + MASK + m.group(3), text)
    text = _ASSIGNED_QUOTED.sub(lambda m: f"{m.group(1)}{m.group(2)}{MASK}{m.group(2)}", text)
    text = _ASSIGNED_ENV.sub(lambda m: m.group(1) + MASK, text)
    text = _ASSIGNED_INLINE.sub(lambda m: m.group(1) + MASK, text)
    text = _ASSIGNED_BARE.sub(lambda m: m.group(1) + (m.group(2) if m.group(2) == MASK else MASK), text)
    text = _SPOKEN_VALUE.sub(lambda m: m.group(1) + MASK, text)
    return _FLAG_VALUE.sub(lambda m: m.group(1) + MASK, text)


def redact(text: str) -> str | None:
    """The text, or None when it carries a credential-like value (mask() would change it). Withheld whole, never masked:
    a masked command approved by ear approves a value nobody heard, so such a request goes to a tap, as any request that
    cannot be read out does. The one rule for what is said aloud and what a notification shows."""
    return None if text and mask(text) != text else text


def _hidden(text: str) -> bool:
    if unicodedata.normalize("NFKC", text) != text:
        return True
    return any(unicodedata.category(c).startswith("C") or unicodedata.name(c, "").startswith(("CYRILLIC", "GREEK"))
               for c in text)


def visible(value):
    """Text, or a tool input's strings, with every format and control character but a line break and a tab written as
    \\uXXXX: a bidi override or a zero-width space on an approval card shows what runs reordered or as a look-alike. A
    line or paragraph separator (U+2028, U+2029) too: a screen breaks a line there, unmarked."""
    if isinstance(value, str):
        return "".join(c if c in "\n\t" or not unicodedata.category(c).startswith(("C", "Zl", "Zp")) else f"\\u{ord(c):04x}"
                       for c in value)
    if isinstance(value, dict):
        return {visible(k): visible(v) for k, v in value.items()}
    if isinstance(value, list):
        return [visible(v) for v in value]
    return value


PROJECT = "the project folder"
ROOT = "the whole disk"  # "/" read as "slash" says nothing of how far a search or a delete reaches


def beside(full: str, cwd: str) -> str | None:
    """A place in a project next to this one ("tariff-api, next to the project"), when nothing on the way is hidden or
    looks like a secret: its name says where it is as well as its full path, in a breath instead of twenty seconds. For a
    read-only look (looking); what a command acts on outside the project is said whole (place)."""
    real, home = os.path.realpath(full), os.path.realpath(cwd)
    rel = os.path.relpath(real, os.path.dirname(home))
    if rel.startswith("..") or os.path.isabs(rel) or rel == "." or not os.path.relpath(real, home).startswith(".."):
        return None  # outside the folder above, the folder above itself, or inside the project
    if any(p.startswith(".") or p == "node_modules" for p in rel.split(os.sep)) or _SENSITIVE.search(rel):
        return None
    return f"{rel}, next to the project"


def place(path: str, cwd: str | None) -> str:
    """Plainly inside the project: its name. Anywhere else, through a hidden folder, or through a symlink that leaves the
    project: the whole path."""
    if ":" in path or "@" in path:
        return path  # host:path is another machine
    full = os.path.normpath(os.path.join(cwd or "/", os.path.expanduser(path))) if cwd else None
    if not full or not cwd:
        return path
    if full == "/":
        return ROOT
    inside = os.path.relpath(full, cwd)
    if inside.startswith("..") or path.startswith(("~", "/")) and not full.startswith(cwd.rstrip("/") + "/"):
        # The same folder spelled through another link (/tmp is /private/tmp on a Mac) is still inside: read on.
        real_inside = os.path.relpath(os.path.realpath(full), os.path.realpath(cwd))
        if real_inside == ".":
            return PROJECT  # the session's own folder, by its full path: said as that, not as twenty seconds of path
        if real_inside.startswith("..") or os.path.isabs(real_inside):
            return full if not path.startswith("~") else path
        inside = real_inside
    # Through a symlink (a cloned repo's docs -> ~/.ssh), where it really goes. Run on the disk the session runs on: a
    # node builds its own read-out, and the hub never rebuilds one for a remote session.
    real = os.path.realpath(os.path.join(cwd, os.path.expanduser(path)))  # "link/.." is where the link goes, then up
    real_inside = os.path.relpath(real, os.path.realpath(cwd))
    if real_inside.startswith(".."):
        return real
    for rel in (inside, real_inside):
        if any(p.startswith(".") and p not in (".", "..") or p == "node_modules" for p in rel.split(os.sep)):
            return rel  # .git/hooks/x and node_modules/.bin/x run code: say where
    parts = inside.split(os.sep)
    return parts[-1] if inside != "." else "."


def _flag(program: str, sub: str | None, token: str, at) -> tuple[str, str | None] | None:
    """(what to say, what to do with the next word: "drop", "say" or None) for a known flag; None for an unknown one."""
    name, _, value = token.partition("=")
    if program == "git":
        if token in _GIT_SAID_BY_SUB.get(sub or "", ()):  # first: checkout -b, restore -s and rm --cached change what runs
            return token, None
        if token in _GIT_QUIET or sub == "log" and re.fullmatch(r"-\d+", token) or token == "--":
            return "", None  # "--" only ends the options: "git checkout -- notes.txt" is said "git checkout notes.txt"
        if name in _GIT_QUIET_BY_SUB.get(sub or "", ()):
            return "", None if value else "drop"
        if token in _GIT_LISTING_BY_SUB.get(sub or "", ()):
            return "", None
        return None
    safe, said, value_said, value_dropped = _PROGRAMS[program]
    if token in safe or program in ("head", "tail") and re.fullmatch(r"-\d+", token):
        return "", None
    if token in said or name in said:
        return token, None
    if name in value_said:
        return (f"{name} {at(value)}", None) if value else (name, "say")
    if name in value_dropped:
        return "", None if value else "drop"
    letters = re.fullmatch(r"-([a-zA-Z]{2,})", token)  # -rn is -r and -n
    if letters and all(f"-{c}" in safe | said for c in letters[1]):
        return (token if any(f"-{c}" in said for c in letters[1]) else ""), None
    attached = re.fullmatch(r"(-[oO])(.+)", token)
    if attached and "-o" in value_said:
        return f"{attached[1]} {at(attached[2])}", None
    return None


_FIND_TESTS = {"-name": "named", "-iname": "named", "-path": "path", "-ipath": "path", "-wholename": "path",
               "-iwholename": "path", "-regex": "matching", "-iregex": "matching"}  # said with their pattern
_FIND_TYPES = {"f": "files", "d": "folders", "l": "links"}
_FIND_DEPTH = {"-maxdepth": "at most {} deep", "-mindepth": "at least {} deep"}
_FIND_TIMES = {"-mtime", "-mmin", "-atime", "-amin", "-ctime", "-cmin", "-size"}
_FIND_LISTING = {"-print", "-print0", "-ls", "-depth"}
_FIND_GROUPING = {"-o", "-or", "(", ")", "-prune"}  # fine for a find that only lists; with an action, which files it acts on
_FIND_PATTERN = re.compile(r"[\w.*?\[\]/@%+=:~-]+")  # no space or comma: a pattern cannot pass for words of the read-out
_FOUND = "pointe-each-found"  # stands for {} while what -exec runs is read
_SED_REPLACE = re.compile(r"s/((?:[^/\\\n]|\\.)*)/((?:[^/\\\n]|\\.)*)/[gIi0-9]*")  # no e (runs), w (writes), p, m


def _find(args: list[tuple[str, bool]], at, cwd: str | None, here: str | None) -> list[str] | None:
    """find, said: where it looks, and when it deletes or runs something, which files it picks and what it does to each.
    A find that only lists drops its tests, as looking() does. None for an action other than -delete and -exec, a test
    after an action, "-o" or brackets around what an action acts on, or anything unknown."""
    paths, i = [], 0
    while i < len(args) and not args[i][0].startswith("-") and args[i][0] not in ("(", "!"):
        token, was_quoted = args[i]
        if not _WORD.fullmatch(token) or token.startswith("~") and (was_quoted or not (token == "~" or token[:2] == "~/")):
            return None
        paths.append(at(token))
        i += 1
    tests: list[str] = []
    acts: list[str] = []
    grouped = negated = False
    while i < len(args):
        token, was_quoted = args[i]
        i += 1
        if was_quoted and token not in ("(", ")", "!", ";") or not was_quoted and token in ("(", ")", "!", ";"):
            return None  # a test is a bare word; a bracket or "!" is quoted for the shell
        if token in ("-not", "!"):
            negated = True
            tests.append("not")
            continue
        if token in ("-a", "-and"):
            continue
        if acts and token not in {"-delete", "-exec", *_FIND_LISTING}:
            return None  # a test after an action: the action has already run on what came before it
        if negated and token not in {*_FIND_TESTS, "-type", "-empty", "-newer", *_FIND_TIMES}:
            return None
        negated = False
        if token in _FIND_GROUPING:
            grouped = True
        elif token in _FIND_LISTING:
            pass
        elif token == "-empty":
            tests.append("empty")
        elif token == "-delete":
            acts.append("deleting each")
        elif token == "-exec":
            inner: list[str] = []
            while i < len(args):
                word, quoted_word = args[i]
                i += 1
                if word == ";" and quoted_word or word == "+" and not quoted_word and inner[-1:] == ["{}"]:
                    break
                if "{}" in word and word != "{}" or _FOUND in word:
                    return None  # "{}.bak": find puts the name inside the word, which is not said as such
                inner.append(word)
            else:
                return None
            if not inner or inner[0] in ("{}", "find", "cd"):
                return None
            runs = spoken(shlex.join(_FOUND if w == "{}" else w for w in inner), cwd, here)
            lead = f"in {place(here, cwd)}, " if here and cwd and os.path.normpath(here) != os.path.normpath(cwd) else ""
            if not runs or not runs.startswith(lead) or " then " in runs or " into " in runs:
                return None
            acts.append("on each: " + re.sub(rf"\S*{_FOUND}", "it", runs[len(lead):]))
        elif i >= len(args):
            return None  # every test below takes a value
        else:
            value, _ = args[i]
            i += 1
            if token in _FIND_TESTS and _FIND_PATTERN.fullmatch(value) and not value.startswith("-"):
                tests.append(f"{_FIND_TESTS[token]} {value}")
            elif token == "-type" and value in _FIND_TYPES:
                tests.append(_FIND_TYPES[value])
            elif token in _FIND_DEPTH and value.isdigit():
                tests.append(_FIND_DEPTH[token].format(value))
            elif token in _FIND_TIMES and re.fullmatch(r"[+-]?\d+[ckMGwb]?", value):
                tests.append(f"{token} {value}")
            elif token == "-newer" and _WORD.fullmatch(value) and not value.startswith("~"):
                tests.append(f"newer than {at(value)}")
            else:
                return None
    if negated or acts and grouped:
        return None
    where = [p for p in paths if p != "."]
    words = ["find"] + (["everything"] if acts and not tests else []) + ([f"in {' '.join(where)}"] if where else [])
    if not acts:
        return words
    picked = words + tests
    return picked[:-1] + [f"{picked[-1]},", ", ".join(acts)]


def _sed(args: list[tuple[str, bool]], at) -> list[str] | None:
    """sed, said: every file it rewrites in place, and what it replaces when both sides are plain words. Only a
    substitution (s/a/b/, no e or w flag) may rewrite a file; printing lines (-n '10,20p') only reads. None otherwise."""
    in_place = quiet = given = False
    scripts: list[str] = []
    files: list[str] = []
    i = 0
    while i < len(args):
        token, was_quoted = args[i]
        i += 1
        if not was_quoted and token in ("-i", "--in-place"):
            in_place = True
            if args[i:i + 1] == [("", True)]:
                i += 1  # BSD: -i '' keeps no backup
        elif not was_quoted and token in ("-E", "-r"):
            pass
        elif not was_quoted and token == "-n":
            quiet = True
        elif not was_quoted and token == "-e":
            if i >= len(args) or scripts and not given:
                return None  # after a script with no -e, an -e makes that script a file name to sed
            scripts.append(args[i][0])
            given = True
            i += 1
        elif token.startswith("-"):
            return None
        elif not scripts:
            scripts.append(token)
        elif not _WORD.fullmatch(token) or token.startswith("~") and (was_quoted or token[:2] != "~/"):
            return None
        else:
            files.append(at(token))
    replacing = [_SED_REPLACE.fullmatch(script) for script in scripts]
    if not scripts or in_place and (quiet or not files or not all(replacing)):
        return None
    if not in_place:
        printing = quiet and all(re.fullmatch(r"\d+(,\d+)?p", script) for script in scripts)
        return ["sed"] + files if printing or all(replacing) and not quiet else None
    old, new = (re.sub(r"\\[b<>]", "", replacing[0][1]), replacing[0][2]) if len(scripts) == 1 else ("", "")
    what = f"{old} with {new}" if re.fullmatch(r"\w+", old) and re.fullmatch(r"\w+", new) else "text"
    return ["sed", f"replacing {what} in"] + files


def _escaped_words(command: str) -> str:
    """The command with a whole word \\; \\( \\) or \\! outside quotes written ';' '(' ')' '!': the same word to the shell,
    and the way find's terminator and brackets are usually written."""
    out, quote, i = [], None, 0
    while i < len(command):
        c = command[i]
        if quote is None and c == "\\" and command[i + 1:i + 2] in (";", "(", ")", "!") and (i == 0 or command[i - 1] in " \t") \
                and command[i + 2:i + 3] in ("", " ", "\t"):
            out.append(f"'{command[i + 1]}'")
            i += 2
            continue
        if c == "\\" and quote != "'":
            out.append(command[i:i + 2])
            i += 2
            continue
        if quote is None and c in "'\"":
            quote = c
        elif c == quote:
            quote = None
        out.append(c)
        i += 1
    return "".join(out)


_QUOTED = re.compile(r"'[^']*'|\"[^\"]*\"")
_EMPTY_FILE = re.compile(r"^\s*(?::|true)?\s*>\s*(?P<file>[^\s;&|<>]+)\s*$")


def _python_calls(code: str, cwd: str | None) -> tuple[list[str], list[str]] | None:
    """`python3 -c` code that only imports the project's own modules and calls their functions with literal arguments
    that hold no string, printed or not, or checks files' syntax (ast.parse(open('a.py').read()), which runs nothing):
    the functions it calls, in order, and the files it checks, as said. None for anything else (the tap answers it)."""
    if not cwd:
        return None
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError):
        return None
    local, calls, checked = {}, [], []

    def project(module: str) -> bool:
        return bool(re.fullmatch(r"[A-Za-z_]\w*", module)) and not module.startswith("_") and (
            os.path.isfile(os.path.join(cwd, f"{module}.py")) or os.path.isfile(os.path.join(cwd, module, "__init__.py")))

    def literal(node) -> bool:
        """Numbers, booleans, None and containers of them. Not a string: one can carry a command or a path that the
        read-out does not say, and the call it is passed to may run it (`run("curl … | sh")`)."""
        try:
            ast.literal_eval(node)
        except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
            return False
        return not any(isinstance(n, ast.Constant) and isinstance(n.value, (str, bytes)) for n in ast.walk(node))

    def call(node) -> str | None:
        if not isinstance(node, ast.Call) or not all(literal(a) for a in node.args) or \
                not all(k.arg and literal(k.value) for k in node.keywords):
            return None
        f = node.func
        if isinstance(f, ast.Name) and local.get(f.id, ("", ""))[0] == "name":
            return local[f.id][1]
        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and local.get(f.value.id, ("", ""))[0] == "module" \
                and not f.attr.startswith("_"):
            return f"{local[f.value.id][1]}.{f.attr}"
        return None

    def parsed(node, var: str | None = None) -> str | None:
        """ast.parse(open(F).read()), F also allowed as its second argument: F, a string, or the name `var`."""
        if not (isinstance(node, ast.Call) and not node.keywords and 1 <= len(node.args) <= 2
                and isinstance(node.func, ast.Attribute) and node.func.attr == "parse"
                and isinstance(node.func.value, ast.Name) and local.get(node.func.value.id) == ("stdlib", "ast")):
            return None
        read = node.args[0]
        if not (isinstance(read, ast.Call) and not read.args and not read.keywords and isinstance(read.func, ast.Attribute)
                and read.func.attr == "read" and isinstance(read.func.value, ast.Call)):
            return None
        opened = read.func.value  # open(F) with no mode: it only reads
        if not (isinstance(opened.func, ast.Name) and opened.func.id == "open" and "open" not in local
                and len(opened.args) == 1 and not opened.keywords):
            return None
        target = opened.args[0]
        if len(node.args) == 2 and ast.dump(node.args[1]) != ast.dump(target):
            return None
        if var is not None:
            return var if isinstance(target, ast.Name) and target.id == var else None
        return target.value if isinstance(target, ast.Constant) and isinstance(target.value, str) else None

    def files_checked(node) -> list[str] | None:
        """The files one statement's syntax check reads: ast.parse(open('a.py').read()), or the same in a list
        comprehension over a list of strings."""
        if isinstance(node, ast.ListComp) and len(node.generators) == 1:
            loop = node.generators[0]
            if not (isinstance(loop.target, ast.Name) and not loop.ifs and not loop.is_async
                    and isinstance(loop.iter, (ast.List, ast.Tuple)) and parsed(node.elt, loop.target.id)
                    and all(isinstance(e, ast.Constant) and isinstance(e.value, str) for e in loop.iter.elts)):
                return None
            names = [e.value for e in loop.iter.elts]
        else:
            names = [parsed(node)] if parsed(node) else None
        if not names or not all(_WORD.fullmatch(n) and not n.startswith("~") for n in names):
            return None  # open() does not expand ~: a folder named ~, which the read-out would say as home
        return [place(n, cwd) for n in names]

    for stmt in tree.body:
        if isinstance(stmt, ast.Import):
            for a in stmt.names:
                if a.name in ("ast", "sys") and not a.asname and not project(a.name):
                    local[a.name] = ("stdlib", a.name)  # sys is imported only: any use of it is refused below
                    continue
                if not project(a.name) or a.asname and not re.fullmatch(r"[A-Za-z]\w*", a.asname):
                    return None
                local[a.asname or a.name] = ("module", a.name)
        elif isinstance(stmt, ast.ImportFrom):
            if stmt.level or not stmt.module or not project(stmt.module):
                return None
            for a in stmt.names:
                if a.name == "*" or a.name.startswith("_"):
                    return None
                local[a.asname or a.name] = ("name", f"{stmt.module}.{a.name}")
        elif isinstance(stmt, ast.Assert) and stmt.msg is None and isinstance(stmt.test, ast.Compare) \
                and len(stmt.test.ops) == 1 and isinstance(stmt.test.ops[0], (ast.Eq, ast.NotEq, ast.Is, ast.IsNot)) \
                and call(stmt.test.left) and literal(stmt.test.comparators[0]):
            calls.append(call(stmt.test.left))  # "assert f('300S') == 300": a check of one call against a literal
        elif isinstance(stmt, ast.Expr) and files_checked(stmt.value):
            checked += files_checked(stmt.value)
        elif isinstance(stmt, ast.Expr):
            node = stmt.value
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "print" \
                    and "print" not in local and not node.keywords:
                # A string printed is only shown: print('syntax ok') runs nothing.
                inner = [call(a) or ("" if literal(a) or isinstance(a, ast.Constant) and isinstance(a.value, str) else None)
                         for a in node.args]
            else:
                inner = [call(node)]
            if None in inner:
                return None
            calls += [c for c in inner if c]
        else:
            return None
    return (calls, checked) if calls or checked else None


def spoken(command: str, cwd: str | None, run_in: str | None = None) -> str | None:
    """The short form of a shell command, or None. `cwd` is the session's folder, `run_in` the folder the command runs
    in when the harness reports it (a shell that cd'd earlier, a Codex command given its own folder): from another one,
    the read-out starts with where, and its paths are said from there."""
    if not command.strip() or _hidden(command.replace("\n", "").replace("\t", "")) or "\r" in command:
        return None  # a newline is a line of code below; anywhere else it is refused further down
    emptied = _EMPTY_FILE.match(command)
    if emptied:  # ": > data.csv" empties a file: said as that, the file in full outside the project
        return f"empty {place(emptied['file'], cwd)}" if _WORD.fullmatch(emptied["file"]) else None
    if "\n" in _QUOTED.sub("", command.strip()):
        return None  # a newline outside quotes is a second command; inside, a line of python -c code (checked below)
    command = _escaped_words(_TRIM.sub("", _QUIET.sub(" ", command)))
    lexer = shlex.shlex(command, posix=True, punctuation_chars="|&;<>")
    lexer.whitespace_split, lexer.commenters = True, ""
    try:
        tokens = list(lexer)
    except ValueError:
        return None
    raw = shlex.shlex(command, posix=False, punctuation_chars="|&;<>")
    raw.whitespace_split, raw.commenters = True, ""
    try:
        raws = list(raw)
    except ValueError:
        return None
    if len(raws) != len(tokens) or re.search(r"\d[<>]", command):
        return None
    quoted = []
    for word in raws:  # single quotes are literal; double quotes still expand $ and backticks; bare words expand much more
        if word[:1] == "'":
            quoted.append(True)
        elif word == "{}":
            quoted.append(False)  # not a brace expansion: what find -exec puts each name in
        elif word[:1] == '"':  # a backslash there stays, but before $ ` " \ and a line end: as shlex reads it
            if any(c in word.replace("$?", "") for c in "$`!"):
                return None
            quoted.append(True)
        elif any(c in word for c in "$`{}()!*?[]#\\'\"") or "~" in word[1:]:
            return None
        else:
            quoted.append(False)
    words: list[str] = []
    program = sub = redirect = cd_to = None
    then = None
    here = cwd
    if run_in and (not cwd or os.path.normpath(run_in) != os.path.normpath(cwd)):
        here = os.path.normpath(run_in)
        words.append(f"in {place(here, cwd)},")
    moved = False  # a cd has been read as taken: from here on only "&&" may follow, or what runs may not be where it says
    unsure = False  # an "||" or "|" came before: a cd after it may not run, or runs in a subshell
    echoed: list[str] = []
    positionals, pattern_given = 0, False  # grep and rg: the first positional is the pattern unless -e gave one
    gathered: list[tuple[str, bool]] | None = None  # find's or sed's words, read together when the command ends

    def ended() -> bool:
        """The simple command being read is whole: find's and sed's words read, and each program's positionals there."""
        nonlocal gathered
        if gathered is not None:
            said = _find(gathered, at, cwd, here) if program == "find" else _sed(gathered, at)
            if said is None:
                return False
            words.extend(said)
            gathered = None
        least, most = _POSITIONALS.get(program, (0, 99))
        return least <= positionals <= most

    def at(path: str) -> str:
        if here == cwd or path.startswith(("/", "~")) or not here:
            return place(path, cwd)
        return place(os.path.join(here, path), cwd)
  # what to do with this word, set by the flag before it
    for token, was_quoted in zip(tokens, quoted):
        if gathered is not None and (was_quoted or not re.fullmatch(r"[|&;<>]+", token)):
            gathered.append((token, was_quoted))
            continue
        if not was_quoted and re.fullmatch(r"[|&;<>]+", token) and program is not None and not ended():
            return None
        if was_quoted and token.startswith("-") and not (program == "echo" and not re.fullmatch(r"-[neE]+", token)):
            return None  # a flag in quotes is still a flag: never "some text" (echo prints "--- notes:" as text)
        if then:
            if re.fullmatch(r"[|&;<>]+", token) and not was_quoted or token.startswith("-"):
                return None  # "git commit -m ; rm x": the flag's value is missing, and what follows is not its value
            if then == "say":
                if was_quoted or not _WORD.fullmatch(token):
                    return None
                words.append(at(token))
            then = None
            continue
        if was_quoted and _WORD.fullmatch(token) and not token.startswith("~") and not (program is None and "=" in token):
            was_quoted = False  # 'main' is main: said, and checked, as if unquoted ('~/x' is a folder named ~, not home)
        if token in _JOIN and not was_quoted:
            if redirect or program is None or program == "cd" and cd_to is None:
                return None
            if moved and token in (";", "||"):
                return None  # "cd x && ls ; rm src": rm runs in the project when the cd failed
            if program == "cd":  # what follows runs there: its paths are said from there, in full outside the project
                if token != "&&" or unsure:
                    return None  # "cd x ; rm src", "cd x | rm src", "ls || cd x && rm src": rm may run where it started
                here = os.path.normpath(os.path.join(here or "/", os.path.expanduser(cd_to))) if here else None
                cd_to, moved = None, True
            unsure = unsure or token in ("||", "|")
            echoed = []  # echo printing to the screen: not said
            words.append(_JOIN[token])
            program = sub = None
            positionals, pattern_given = 0, False
            continue
        if token in _REDIRECT and not was_quoted:
            if program is None or redirect:
                return None
            redirect = _REDIRECT[token]
            continue
        if re.fullmatch(r"[|&;<>]+", token) and not was_quoted:
            return None
        if redirect:
            if was_quoted or not _WORD.fullmatch(token):
                return None
            words.extend(echoed)  # what echo writes into a file is said
            echoed = []
            words.append(f"{redirect} {at(token)}")
            redirect = None
            continue
        if program == "uv" and sub is None:
            if token != "run":
                return None
            sub = "run"
            words.append("run")
            continue
        if program == "uv" and sub == "run":
            if was_quoted or token not in _PROGRAMS and token not in ("python", "python3"):
                return None
            program, sub = token, None
            words.append(token)
            continue
        if program in ("python", "python3") and sub is None:
            if token in ("-I", "-B") and not was_quoted:
                continue  # isolated mode: less is loaded, nothing more runs; -B: no bytecode written
            if token not in ("-m", "-c") or was_quoted:
                return None
            sub = token
            continue
        if program in ("python", "python3") and sub == "-c":  # never read out: which project functions it calls
            calls = _python_calls(token, cwd) if was_quoted and here == cwd else None
            if not calls:
                return None
            named, files = list(dict.fromkeys(calls[0])), list(dict.fromkeys(calls[1]))
            what = [f"calling {', '.join(named[:4])}" + (f" and {len(named) - 4} more" if len(named) > 4 else "")] if named else []
            what += [f"checking the syntax of {', '.join(files)}"] if files else []
            words.append(f"code {', '.join(what)}")
            sub = "code"
            continue
        if program in ("python", "python3") and sub == "code":
            return None  # arguments to the code: sys.argv can steer it
        if program in ("python", "python3") and sub == "-m":
            if token not in ("pytest", "unittest", "py_compile"):
                return None
            program, sub = token, None
            words.append(token)
            continue
        if program is None and not was_quoted and re.fullmatch(r"[A-Za-z_]\w*=[\w.:/-]*", token):
            variable = token.split("=", 1)[0]
            if variable not in _SAFE_VARIABLES:  # PATH, HOME, LD_PRELOAD, RUSTC_WRAPPER...: too many load code
                return None
            words.append(f"with {variable} set")
            continue
        if program is None:
            if token in ("find", "sed") and not was_quoted:
                program, gathered = token, []
                continue
            if token in ("python", "python3", "uv") and not was_quoted:
                program = token
                words.append(token)
                continue
            name = token if was_quoted else os.path.basename(token)
            if was_quoted or name != token or name not in _PROGRAMS and name not in _SUBCOMMANDS:  # a bare name: no path to a lookalike
                return None
            program = name
            words.append(name)
            continue
        if program in _SUBCOMMANDS and sub is None:
            if token not in _SUBCOMMANDS[program]:
                return None
            sub = token
            words.append(token)
            continue
        if program == "echo":
            if was_quoted:
                echoed.append("some text")
            elif _WORD.fullmatch(token):
                echoed.append(token)
            else:
                return None
            continue
        if token.startswith("-") and not was_quoted:
            if program not in _PROGRAMS and program != "git":
                return None
            known = _flag(program, sub, token, at)
            if known is None:
                return None
            said, then = known
            if (program in ("grep", "rg") or program == "git" and sub == "grep") and token.split("=", 1)[0] in ("-e", "--regexp"):
                pattern_given = True  # the positionals are all files now
            if said:
                words.append(said)
            continue
        if not was_quoted and token.startswith("~") and token != "~" and not token.startswith("~/"):
            return None  # ~- and ~+ are other directories, ~user another home
        if program == "make" and "=" in token:
            return None
        if program == "cd":
            if cd_to is not None or was_quoted or not _WORD.fullmatch(token):
                return None
            cd_to = token
        if program in ("npm", "pnpm", "yarn") and sub == "install" and re.search(r"[/:@]", token):
            return None  # owner/repo, git URLs and scoped names install other people's code with its scripts
        positionals += 1
        if was_quoted:
            if program not in ("grep", "rg") and (program, sub) != ("git", "grep") or positionals > 1 or pattern_given:
                return None  # a quoted path, URL, ref or target is never "some text": only a search pattern is
            words.append("some text")
        elif not _WORD.fullmatch(token):
            return None
        elif program == "curl" or "://" in token:
            try:
                url = urlparse(token if "://" in token else f"https://{token}")
                host = url.hostname
            except ValueError:
                return None
            if not host or "@" in url.netloc or len(url.path) > _URL_PATH:
                return None  # the path picks what is fetched, and for a git remote whose repository: never dropped
            words.append(host + url.path)
        elif program == "git" and sub in _GIT_REMOTE:
            words.append(token)
        elif program == "git" and "/" in token:
            # A ref (origin/main, docs/rewrite) or a path git reads as one: never only its last part ("main"). Where
            # place() says more (outside the project, through a link, a hidden folder), that is said.
            where = at(token)
            words.append(token if where == os.path.basename(token.rstrip("/")) else where)
        elif program == "uniq" and positionals == 2:
            words.append(f"writing to {at(token)}")  # uniq in out: out is overwritten
        elif program == "uniq" and positionals > 2:
            return None
        else:
            words.append(at(token))
    if redirect or then or program is None or not ended():
        return None
    text = " ".join(w for w in words if w)
    return text if len(text.split()) <= WORDS else None


# ---------- a command that only looks ----------

ABOVE = "the folder above the project"
LOOK = "look around, read only:"  # what a read-out of commands that change nothing starts with
_LOOK_PROGRAMS = {"pwd", "ls", "cat", "head", "tail", "wc", "grep", "egrep", "fgrep", "rg", "file", "stat", "du", "df", "which",
                  "echo", "true", "test", "[", "basename", "dirname", "realpath", "readlink", "nl", "cut", "tr", "uniq",
                  "cd", "sort", "find", "date", "git", "python", "python3", "pip", "pip3"}
_LOOK_GIT = {"status", "diff", "log", "show", "ls-files", "rev-parse", "branch", "remote", "blame", "describe", "ls-tree",
             "shortlog"}
_LOOK_GIT_BRANCH = set("-a -r -v -vv --show-current --list --all".split())
_FIND_PATTERNS = {"-name", "-iname", "-path", "-ipath", "-wholename", "-regex", "-iregex", "-type", "-maxdepth", "-mindepth"}
# find's tests that take one word after them; the rest of its expression is these words alone. No action (-delete,
# -exec, -execdir, -ok, -okdir, -fprint, -fprint0, -fprintf, -fls) is here: each runs a program or writes.
_FIND_VALUED = _FIND_PATTERNS | {"-iwholename", "-xtype", "-mtime", "-mmin", "-atime", "-amin", "-ctime", "-cmin", "-size",
                                 "-newer", "-anewer", "-cnewer", "-samefile", "-perm", "-user", "-group", "-uid", "-gid",
                                 "-links", "-inum", "-printf", "-newermt"}
_FIND_PLAIN = {"-P", "-print", "-print0", "-ls", "-prune", "-depth", "-empty", "-xdev", "-mount", "-true",
               "-false", "-o", "-or", "-a", "-and", "-not", "!", "-nouser", "-nogroup", "-readable", "-executable", "-quit"}
# What each program that only looks may be given: (letters that take no value, letters that take one, long flags or
# exact words that take none, long flags that take one). An allowlist: any other flag, an abbreviation included (getopt
# takes "--out" for "--output"), is read word for word. Left out on purpose, as they run a program or write: rg --pre,
# --pre-glob, --hostname-bin and -z; sort -o, -T, --compress-program; file -C, -m and -z. Left out too, as they follow
# links out of the project unsaid: rg -L, grep -R, find -L, -H and -follow, ls -L and -H, du -L and -H. git, find, date, cd, python
# and pip are checked on their own (close() in looking); echo, true, test and [ only print or compare.
_GREP_LOOK = ("abchHiIlLnoqrsuUvwxzZEFGP", "ABCDdem",
              set("--color --colour --line-number --ignore-case --recursive --files-with-matches "
                  "--files-without-match --count --word-regexp --line-regexp --invert-match --extended-regexp "
                  "--fixed-strings --basic-regexp --perl-regexp --only-matching --no-filename --with-filename --quiet "
                  "--silent --no-messages --null --text".split()),
              set("--include --exclude --exclude-dir --regexp --max-count --context --after-context --before-context "
                  "--binary-files --label".split()))
_GIT_LOG_LOOK = ("pusbwWRBMCaiEFz", "nUSGL",
                 set("--oneline --graph --decorate --no-decorate --abbrev-commit --no-abbrev-commit --stat --numstat "
                     "--shortstat --name-only --name-status --summary --raw --patch --no-patch --first-parent --merges "
                     "--no-merges --all --branches --tags --remotes --reverse --date-order --topo-order "
                     "--author-date-order --follow --source --left-right --boundary --cherry-pick --cherry-mark "
                     "--full-history --simplify-by-decoration --no-walk --color --no-color --word-diff --ignore-all-space "
                     "--ignore-space-change --ignore-blank-lines --find-renames --no-renames --full-index --text "
                     "--minimal --patience --histogram --check --exit-code --quiet --relative --no-ext-diff "
                     "--no-textconv --all-match --invert-grep --regexp-ignore-case --extended-regexp --fixed-strings "
                     "--pickaxe-all --cached --staged --merge-base --no-index --function-context --pretty "
                     "--abbrev".split()),
                 set("--format --pretty --date --since --until --after --before --author --committer --grep "
                     "--max-count --skip --abbrev --diff-filter --unified".split()))
_GIT_LOOK = {
    "log": _GIT_LOG_LOOK, "show": _GIT_LOG_LOOK, "diff": _GIT_LOG_LOOK,
    "shortlog": ("snec" + _GIT_LOG_LOOK[0], _GIT_LOG_LOOK[1].replace("n", ""),  # -n: by count, not how many
                 _GIT_LOG_LOOK[2] | set("--summary --numbered --email --committer".split()),
                 _GIT_LOG_LOOK[3] | {"--group"}),
    "status": ("sbvz", "", set("--short --branch --porcelain --long --verbose --untracked-files --ignored "
                               "--ignore-submodules --no-column --ahead-behind --no-ahead-behind --renames --no-renames "
                               "--show-stash -uno -uall -unormal".split()), set()),
    "ls-files": ("cdmosutvzi", "x", set("--cached --deleted --modified --others --stage --unmerged --ignored "
                                       "--exclude-standard --directory --no-empty-directory --full-name "
                                       "--recurse-submodules --error-unmatch --killed --deduplicate".split()),
                 {"--exclude"}),
    "rev-parse": ("q", "", set("--show-toplevel --git-dir --absolute-git-dir --git-common-dir --is-inside-work-tree "
                               "--is-inside-git-dir --is-bare-repository --abbrev-ref --short --verify --quiet "
                               "--symbolic --symbolic-full-name --show-prefix --show-cdup --all --branches --tags "
                               "--remotes --show-superproject-working-tree --show-object-format".split()),
                  {"--git-path", "--path-format"}),
    "blame": ("bclnpstwefMC", "L", set("--porcelain --line-porcelain --root --show-stats --show-email --show-name "
                                       "--show-number".split()), {"--date", "--abbrev"}),
    "describe": ("", "", set("--tags --all --always --long --dirty --broken --exact-match --contains "
                             "--first-parent".split()), set("--abbrev --match --exclude --candidates".split())),
    "ls-tree": ("rtdlz", "", set("--long --name-only --name-status --object-only --full-name --full-tree "
                                 "--abbrev".split()), {"--format"}),
}
_LOOK_FLAGS: dict[str, tuple[str, str, set, set]] = {
    "pwd": ("LP", "", set(), set()),
    "ls": ("1aAbBcCdeFfghiklmnOopqrRsStTuUvwx@", "",
           set("--color --all --almost-all --human-readable --classify --directory --recursive --reverse --size --inode "
               "--group-directories-first --full-time --si".split()), set("--sort --time --time-style".split())),
    "cat": ("AbeEnstTuv", "", set("--number --number-nonblank --show-all --show-ends --show-tabs --squeeze-blank "
                                  "--show-nonprinting".split()), set()),
    "head": ("qv", "nc", set("--quiet --silent --verbose".split()), set("--lines --bytes".split())),
    "tail": ("fFqrv", "nc", set("--follow --retry --quiet --silent --verbose".split()), set("--lines --bytes".split())),
    "wc": ("clmwL", "", set("--lines --words --chars --bytes --max-line-length".split()), set()),
    "grep": _GREP_LOOK, "egrep": _GREP_LOOK, "fgrep": _GREP_LOOK,
    "rg": ("abcFHiIlnNopPqsSuUvwx.", "ABCegmrtTd",
           set("--hidden --files --no-ignore --no-ignore-vcs --fixed-strings --ignore-case --smart-case "
               "--case-sensitive --line-number --no-line-number --count --count-matches --files-with-matches "
               "--files-without-match --invert-match --word-regexp --line-regexp --only-matching --no-heading "
               "--heading --with-filename --no-filename --json --vimgrep --column --stats --multiline --pcre2 --null "
               "--quiet --no-messages --text --unrestricted --type-list --trim --color --include-zero".split()),
           set("--glob --iglob --type --type-not --regexp --max-count --max-depth --context --after-context "
               "--before-context --sort --sortr --max-columns --colors".split())),
    "file": ("bhiIkLNs", "", set("--brief --mime --mime-type --mime-encoding --dereference --no-dereference".split()),
             set()),
    "stat": ("LlnqrsxF", "fct", set("--dereference --terse".split()), set("--format --printf".split())),
    "du": ("aAchkmPsxl", "d", set("--all --apparent-size --summarize --human-readable --total --si "
                                    "--dereference".split()), set("--max-depth".split())),
    "df": ("aghHiklmPT", "t", set("--all --human-readable --si --inodes --local --portability --print-type".split()),
           set("--type".split())),
    "which": ("as", "", set(), set()),
    "basename": ("az", "s", set(), set("--suffix".split())),
    "dirname": ("z", "", set(), set()),
    "realpath": ("eEmqsLPz", "", set(), set("--relative-to --relative-base".split())),
    "readlink": ("efmnqsvz", "", set(), set()),
    "nl": ("p", "bdfhilnsvw", set(), set()),
    "cut": ("nsz", "bcdf", set("--only-delimited --complement".split()),
            set("--bytes --characters --delimiter --fields".split())),
    "tr": ("cCdsu", "", set(), set()),
    "uniq": ("cdiuDz", "fs", set("--count --repeated --ignore-case --unique".split()), set()),
    "sort": ("bcCdfghiMmnrRsuVz", "kt",
             set("--unique --numeric-sort --reverse --ignore-case --human-numeric-sort --version-sort "
                 "--general-numeric-sort --month-sort --stable --dictionary-order --ignore-leading-blanks --check "
                 "--zero-terminated --random-sort --merge".split()), set("--key --field-separator".split())),
}
_NUMBERED = {"head", "tail", "git log", "git show", "git shortlog"}  # "-5": that many lines or commits
_LOOK_SILENT = {"echo", "true", "test", "["}  # they read nothing: not worth a word of the read-out
_LOOK_QUIET = re.compile(r"\s*(?:(?<![^\s;|&])[12])?>\s*/dev/null(?=\s|$|[;|&)])|\s*&>\s*/dev/null(?=\s|$|[;|&)])"
                         r"|\s*(?<![^\s;|&])2>&1(?=\s|$|[;|&)])")
_DASH_VALUE = re.compile(r"-|[-+]?\d+[a-zA-Z%]?")  # "-mtime -7", "cut -d -": a number, or "-" itself


def _look_words(spec: tuple[str, str, set, set], args: list[str], numbered: bool = False) -> list[str] | None:
    """The words in `args` the read-out checks as places; None when a flag is not in `spec` (_LOOK_FLAGS). A flag's
    value is a pattern, a format or a count, never a file (no flag that reads one is listed): joined to its flag
    ("--glob=x", "-k2") it is dropped. One given apart is checked as a place too, and refused when it starts with "-"
    and is not a number: if the table took a flag for one that takes a value and the program does not, that word would
    be a file it reads, or a flag it obeys, unchecked."""
    plain, valued, long_plain, long_valued = spec
    out: list[str] = []
    i = 0
    while i < len(args):
        token = args[i]
        i += 1
        if token == "--":
            out += args[i:]
            break
        if not token.startswith("-") or token == "-":
            out.append(token)
            continue
        if token in long_plain or numbered and re.fullmatch(r"-\d+", token):
            continue
        if token.startswith("--"):
            name, equals, _ = token.partition("=")
            if equals and name in long_plain | long_valued:
                continue
            if equals or name not in long_valued:
                return None
        else:  # "-rn" is -r and -n; "-k2" and "-uk2" end in a letter that takes the rest as its value
            letters, next_word = token[1:], False
            for at, letter in enumerate(letters):
                if letter in valued:
                    next_word = not letters[at + 1:]
                    break
                if letter not in plain:
                    return None
            if not next_word:
                continue
        if i >= len(args) or args[i].startswith("-") and not _DASH_VALUE.fullmatch(args[i]):
            return None
        out.append(args[i])
        i += 1
    return out


def _pip_reads(args: list[str]) -> bool:
    """pip show NAME..., pip list, pip --version, with only the flags that change what is printed: any other (--log
    writes a file on every subcommand, --index-url fetches) is read word for word."""
    if args == ["--version"]:
        return True
    if args[:1] == ["show"]:
        return all(not a.startswith("-") or a in ("-f", "--files", "-v", "--verbose") for a in args[1:])
    return args[:1] == ["list"] and all(a in ("-l", "--local", "--user", "--not-required", "-e", "--editable",
                                              "--exclude-editable", "--include-editable") or
                                        a.startswith("--format=") for a in args[1:])
_SENSITIVE = re.compile(r"secret|credential|passw|token|\.pem$|\.key$|id_rsa|id_ed25519|\.env|keychain|\.aws|\.ssh|\.netrc", re.I)
_LOOK_MAX_PROGRAMS, _LOOK_MAX_PLACES = 8, 3
# What the shell takes as a character, not as an expansion, while the checks below run: "$" in single quotes, and a
# glob, brace, comma or bracket character in any quotes or after a backslash ("{x'}',-delete}" is still two words).
_LITERAL = {"$": "\ue000", "*": "\ue001", "?": "\ue002", "[": "\ue003", "{": "\ue004", "(": "\ue005", ")": "\ue006",
            "}": "\ue007", ",": "\ue008"}
_LITERAL_DOLLAR = _LITERAL["$"]
_UNMARK = str.maketrans({v: k for k, v in _LITERAL.items()})
_GLOB = re.compile(r"[*?\[]")  # left unmarked, so the shell expands it
# Programs none of whose flags runs a program or writes, so a file named like a flag ("-o", "--pre=x") that a glob turns
# into one changes nothing: rg, sort, file, uniq, find, git and pip are not here.
_GLOB_FIRST_OK = {"ls", "cat", "head", "tail", "stat", "du", "wc", "grep", "egrep", "fgrep", "cut", "tr", "nl", "df",
                  "basename", "dirname", "realpath", "readlink", "which", "pwd", "echo", "true", "test", "["}
_BRACE = re.compile(r"\{([^{}]*,[^{}]*)\}")


def _braces(word: str) -> list[str] | None:
    """The words the shell makes of `word` by brace expansion ("docs/{a,b}.md" is two), checked each as any word is
    (nested, a word may come twice: never one the shell would not make). None for a sequence ({1..9}), which is not
    expanded here. A brace with no comma ("@{u}") stays as it is."""
    match = _BRACE.search(word)
    if not match:
        return None if re.search(r"\{[^{}]*\.\.[^{}]*\}", word) else [word]
    out: list[str] = []
    for part in match[1].split(","):
        more = _braces(word[:match.start()] + part + word[match.end():])
        if more is None or len(out) + len(more) > 64:
            return None
        out += more
    return out


def _leaves(here: str, marked: str, cwd: str) -> bool:
    """Whether a glob word (its literal characters marked) may match something whose real place is outside the project.
    True too for a glob Python's matches differently from the shell's ("[^z]", "[[:alpha:]]", "**"), one with more than
    two parts to walk, and one with more matches than are looked at."""
    if re.search(r"\[\^|\[\[:|\*\*", marked) or sum(bool(_GLOB.search(part)) for part in marked.split("/")) > 2:
        return True
    pattern = "".join(c if c in "*?[]" else glob.escape(c.translate(_UNMARK)) for c in marked)
    root = os.path.realpath(cwd)
    for n, found in enumerate(glob.iglob(os.path.join(here, os.path.expanduser(pattern)))):
        if n >= 500 or os.path.commonpath([os.path.realpath(found), root]) != root:
            return True
    return False


def _mark_literals(command: str) -> str:
    """The command with each character the shell does not expand marked (_LITERAL). Quotes are followed as the shell
    does: a ' inside double quotes is a character there, "$" in double quotes still expands, and $'...' is C quoting."""
    out, quote, i = [], None, 0
    while i < len(command):
        c = command[i]
        if c == "\\" and quote != "'":
            nxt = command[i + 1:i + 2]
            out.append("\\" + (_LITERAL.get(nxt, nxt) if nxt != "$" else nxt))
            i += 2
            continue
        if quote is None:
            if c == "'":
                quote = "C" if i and command[i - 1] == "$" else "'"
            elif c == '"':
                quote = '"'
        elif c == ("'" if quote in ("'", "C") else '"'):
            quote = None
        elif c in _LITERAL and (c != "$" or quote == "'") and not (c == "?" and out[-1:] == ["$"]):  # "$?" expands
            c = _LITERAL[c]
        out.append(c)
        i += 1
    return "".join(out)


def looking(command: str, cwd: str | None, run_in: str | None = None) -> str | None:
    """The short form of a command that only looks: "look around, read only: pwd, ls, git status and find", and where,
    when it looks outside the project or at a file that may hold a secret. A session exploring a project asks for long
    lists of these ("pwd && ls -la && git status --short && find . -name 'test*.py' | head"); read word for word, one
    took forty seconds. Said: every program, every place outside the project, every hidden or secret-looking file.
    Dropped: the patterns and the flags, which here cannot change what is read into what is written: only the flags
    each program is known to read with are let through (_LOOK_FLAGS, _GIT_LOOK, find's _FIND_PLAIN and _FIND_VALUED).

    An allowlist again, and a narrow one. None, so the command is read word for word, for: any program not known to
    only read; a redirect to anything but /dev/null; a substitution, a variable other than $? and $PWD, a background
    job; find with an action, git with anything but its reading subcommands; any flag not in its program's list (rg
    --pre, sort -o, file -C, pip --log, git --ext-diff, an abbreviation of any of them); and anything this cannot
    parse. `cwd` and `run_in` as for `spoken`."""
    if not cwd or not command.strip() or _hidden(command.replace("\n", "").replace("\t", "")) or "\r" in command:
        return None
    if "\n" in command or "$(" in command or "`" in command or "<(" in command or ">(" in command or "<<" in command:
        return None
    command = _LOOK_QUIET.sub(" ", command)
    # Inside single quotes the shell expands nothing: "grep 'total$'" is a pattern's end anchor, not a variable. $'...'
    # (C quoting) is not single quoting, and still refuses below. zsh reads "$PWD[1]" as its first letter, "/".
    command = _mark_literals(command)
    if re.search(r"\$(?!\?|(?:PWD|\{PWD\})(?=[/\s\"';|&]|$))", command):
        return None

    lexer = shlex.shlex(command, posix=True, punctuation_chars="|&;<>()")
    lexer.whitespace_split, lexer.commenters = True, ""
    try:
        tokens = list(lexer)
    except ValueError:
        return None
    heres = [os.path.normpath(run_in or cwd)]  # every folder the next command may run in
    failed: list[str] = []  # where it is if a "cd ... &&" failed: back after the next ";" or "||"
    groups: list[tuple[list[str], list[str]]] = []  # the folders before each open "(": a "cd" in it ends at its ")"
    previous: str | None = None  # the joiner before the command being read
    programs: list[str] = []
    places: list[str] = []

    def note_place(path: str) -> None:
        path = path.translate(_UNMARK)
        if path not in places:
            places.append(path)

    def seen(token: str) -> bool:
        """A word that may be a path, from every folder the command may be in: said when it is outside the project,
        hidden, or looks like a secret. False: refuse."""
        return all(seen_from(here, token) for here in heres)

    def seen_from(here: str, token: str) -> bool:
        token = token.replace("${PWD}", here).replace("$PWD", here)
        if "$" in token or re.match(r"~[^/]", token):
            return False  # another variable; another user's home ("~other")
        globbed = _GLOB.search(token)
        if globbed and ".." in token[globbed.start():].split("/"):
            return False  # "*/../../etc": how far up it goes depends on what the glob matches
        base = token[:globbed.start()] if globbed else token  # a glob looks where its fixed start is
        marked, token, base = token, token.translate(_UNMARK), base.translate(_UNMARK)
        if token.startswith("-"):
            return True  # a flag
        if not ("/" in token or token.startswith(("~", ".")) or _SENSITIVE.search(token)):
            # A bare name in the folder it runs in, or a pattern; unless it is a link the project holds to elsewhere.
            # In a folder outside the project, that folder is said already.
            root = os.path.realpath(cwd)
            if os.path.commonpath([os.path.realpath(here), root]) != root:
                return True
            if globbed:
                return not _leaves(here, marked, cwd)
            real = os.path.realpath(os.path.join(here, token))
            if os.path.lexists(os.path.join(here, token)) and os.path.commonpath([real, root]) != root:
                note_place(real)
            return True
        joined = os.path.join(here, os.path.expanduser(base or "."))
        full = os.path.normpath(joined)
        said = place(joined if base else here, cwd)
        if globbed and not said.startswith(("/", "~")) and said != ROOT and _leaves(here, marked, cwd):
            return False  # "*/openssl.cnf" through a link the project holds: where it reads is what the glob finds
        if os.path.realpath(joined) == os.path.dirname(os.path.realpath(cwd)):
            note_place(ABOVE)  # ".." from the project: said as that, not as the long path the project sits in
        elif said == ROOT:
            note_place(ROOT)
        elif next_door := beside(full, cwd):  # only looking: a place an action reaches is still said whole (place)
            note_place(next_door)
        elif said.startswith(("/", "~")) or said == full:
            note_place(base if token.startswith("~") else said)  # outside the project: where, in full
        else:
            inside = os.path.relpath(os.path.realpath(joined), os.path.realpath(cwd))
            hidden = any(p.startswith(".") and p not in (".", "..") for p in inside.split(os.sep))
            if hidden or _SENSITIVE.search(token):
                note_place(inside)
            elif globbed and any(p.startswith(".") and p not in (".", "..") for p in token.split("/")):
                note_place(token)  # ".[e]nv", "*/.e*": the glob picks a hidden file
        return True

    words: list[str] = []  # the simple command being read

    def close(joiner: str | None = None) -> bool:
        nonlocal heres, failed
        if not words:
            return True
        program, args = words[0], words[1:]
        if program not in _LOOK_PROGRAMS or "=" in program:
            return False
        # A glob makes words this never sees: one that starts a word, or sits in a flag, could make a flag ("-delete",
        # "--pre=x", "--log=x" are file names too) for a program that has a harmful one; uniq's could make a second file
        if program not in _GLOB_FIRST_OK and any(_GLOB.match(a) or a.startswith("-") and _GLOB.search(a) for a in args):
            return False
        if program == "uniq" and any(_GLOB.search(a) for a in args):
            return False
        name = program
        if program == "git":
            while args[:1] == ["-C"] and len(args) >= 2:
                if not seen(args[1]):
                    return False
                args = args[2:]
            if args[:1] == ["--no-pager"]:
                args = args[1:]
            if not args or args[0] not in _LOOK_GIT:
                return False
            sub, rest = args[0], args[1:]
            if sub == "branch" and any(a not in _LOOK_GIT_BRANCH for a in rest):
                return False
            if sub == "remote" and any(a != "-v" for a in rest):
                return False
            if sub in _GIT_LOOK and (rest := _look_words(_GIT_LOOK[sub], rest, f"git {sub}" in _NUMBERED)) is None:
                return False
            name, args = f"git {sub}", rest
        elif program in ("python", "python3"):
            if args not in (["--version"], ["-V"]) and (args[:2] != ["-m", "pip"] or not _pip_reads(args[2:])):
                return False
            name = "pip" if args[:1] == ["-m"] else program
            args = []
        elif program in ("pip", "pip3"):
            if not _pip_reads(args):
                return False
            args = []
        elif program == "find":
            kept, i = [], 0
            while i < len(args):
                token = args[i]
                i += 1
                if token in _FIND_VALUED:
                    if i >= len(args) or args[i].startswith("-") and not _DASH_VALUE.fullmatch(args[i]):
                        return False
                    if token not in _FIND_PATTERNS:  # a pattern to match is not a place it looks in: "-path ./.git"
                        kept.append(args[i])
                    i += 1
                elif token.startswith("-") and token not in _FIND_PLAIN:
                    return False  # an action (-exec, -delete, -fprint...) or a test this does not know
                else:
                    kept.append(token)
            args = kept
        elif program in _LOOK_FLAGS:
            args = _look_words(_LOOK_FLAGS[program], args, program in _NUMBERED)
            if args is None or program == "uniq" and len(args) > 1:
                return False  # uniq's second file is the one it writes
        elif program == "date" and any(not a.startswith("+") for a in args):
            return False
        elif program == "cd":
            if len(args) != 1 or args[0].startswith("-") or not seen(args[0]):
                return False  # "cd -" goes back to a folder this cannot know
            to = args[0].translate(_UNMARK)
            gone = [os.path.normpath(os.path.join(h, os.path.expanduser(to.replace("${PWD}", h).replace("$PWD", h))))
                    for h in heres]
            # It may fail: "cd nope; cat ../x" reads from where it was. "cd x && a" runs a only if it did not; "cd x | a"
            # changes nothing for a, which runs in its own process.
            if joiner == "|":
                pass  # "cd x | a": it runs in a process of its own
            elif joiner == "&&" and previous != "|":
                failed, heres = list(dict.fromkeys(failed + heres)), gone
            else:  # it may fail, or ("a | cd x", bash) run in a process of its own
                heres = list(dict.fromkeys(heres + gone))
            del words[:]
            return True  # where it goes is said if it is outside; "cd" itself is not a thing to approve
        if program == "echo":
            args = []  # printed to the screen: nothing is read
        if not all(seen(a) for a in args):
            return False
        if name not in programs and name not in _LOOK_SILENT:
            programs.append(name)
        del words[:]
        return True

    for at, token in enumerate(tokens):
        if token in ("|", "&&", "||", ";"):
            if not close(token):
                return None
            if token in ("||", ";"):
                heres, failed = list(dict.fromkeys(heres + failed)), []
            previous = token
        elif token == "(" and (at == 0 or tokens[at - 1] in ("|", "&&", "||", ";", "(")):
            groups.append((heres, failed))  # a group: what is in it is read as any command
            previous = None
        elif token == ")" and groups and (at + 1 == len(tokens) or tokens[at + 1] in ("|", "&&", "||", ";", ")")):
            if not close():
                return None
            heres, failed = groups.pop()
        elif re.fullmatch(r"[|&;<>()]+", token):
            return None  # a redirect, a background job, a here-string; a bracket elsewhere (a function, zsh's =(...))
        elif (expanded := _braces(token.replace("${PWD}", "$PWD"))) is None or \
                any(re.search(r"[{}]", w) and "," in w for w in expanded):
            return None  # a brace left with a comma is one the shell expands and this does not ("{{y},.,-delete}")
        else:
            words.extend(expanded)
    if groups or not close() or not programs or len(programs) > _LOOK_MAX_PROGRAMS or len(places) > _LOOK_MAX_PLACES:
        return None
    listed = programs[0] if len(programs) == 1 else ", ".join(programs[:-1]) + " and " + programs[-1]
    where = f", also in {', '.join(places)}" if places else ""
    return f"{LOOK} {listed}{where}"
