"""A command that only looks is read out as that, in a few words; anything that could change something is not.

From the sprint's measured round (apr-03, apr-04, apr-05 before the change): a session exploring its project asked for
"pwd; cd … && pwd && ls -la && git status --short; grep -ril … | head -20; find . -path ./.git -prune …", and the
word-for-word read-out took 38 seconds, path part by path part. Now: "look around, read only: pwd, ls, git status,
grep, head and find". Every program is said, and every place outside the project or file that may hold a secret. The
list of what only looks is narrow, and each way around it found in review is a test below: those are read word for word.

uv run pytest -q tests/test_readout_looking.py
"""

import os
import sys
from pathlib import Path

import pytest

sys.path[0:0] = [str(Path(__file__).resolve().parents[1])]

from pointe import guards  # noqa: E402
from pointe import readout  # noqa: E402


@pytest.fixture
def cwd(tmp_path):
    path = str(tmp_path / "atlas")
    os.makedirs(path)
    return path


def said(command: str, cwd: str) -> str:
    return guards.spoken_request("Bash", {"command": command}, cwd)


def test_a_session_exploring_its_project_is_read_in_a_few_words(cwd):
    command = (f'pwd; cd {cwd} && pwd && ls -la && git status --short; grep -ril "unirest" --exclude-dir=.git . '
               f'2>/dev/null | head -20; find . -path ./.git -prune -o -name "*.py" -print')
    out = said(command, cwd)
    assert out == "look around, read only: pwd, ls, git status, grep, head and find"
    assert len(out.split()) <= 14  # about six seconds, against 38 word for word


def test_a_place_outside_the_project_is_said(cwd):
    out = said("pwd && ls -la /tmp | head -50 && find /tmp -maxdepth 3 -name 'scratch.txt' 2>/dev/null", cwd)
    assert out == "look around, read only: pwd, ls, head and find, also in /tmp"
    assert said("cd /etc; ls; cat hosts | wc -l", cwd).endswith("also in /etc")


def test_the_projects_own_folder_by_its_full_path_is_not_a_place_to_name(cwd):
    assert said(f'ls -la {cwd}; echo "exit=$?"; git -C {cwd} status --short', cwd) == "look around, read only: ls and git status"
    assert said('find "$PWD" -maxdepth 2 -name "*.toml" | sort | head', cwd) == "look around, read only: find, sort and head"


def test_a_hidden_file_or_one_that_may_hold_a_secret_is_said(cwd):
    assert said("find . -name '*.json'; cat config/credentials.json | head -5", cwd).endswith("also in config/credentials.json")
    assert said("find . -name '*.yml'; wc -l .github/workflows/ci.yml", cwd).endswith("also in .github/workflows/ci.yml")
    assert "~/.ssh" in said("find . -name x; cat ~/.ssh/config; pwd", cwd)


@pytest.mark.parametrize("command", [
    "ls && rm -rf build",  # a program that changes something
    "find . -name '*.pyc' -delete", "find . -exec rm {} \;", "find . -name x -ok rm {} \;", "find . -fprint out.txt",
    "ls > out.txt", "ls >> out.txt", "cat a | sort -o a", "cat a | sort --output=a", "cat < /etc/passwd",
    "ls $(rm x)", "ls `id`", "cat <(rm x)", "ls & rm x", "FOO=1 ls", "cat $HOME/.netrc", "ls ${HOME}",
    "git branch newone", "git diff --output=x", "git log -o x", "git stash", "git checkout .", "git -C /tmp reset --hard",
    "grep -r key . | xargs rm", "ls; python3 x.py", "python3 -c 'import os'", "ls; sh x.sh", "ls | tee out.txt; pwd; pwd; x",
    "pwd\nrm -rf x", "date -s 2020-01-01", "env", "printenv", "sed -n 1p a", "awk '{print}' a", "tree -o out.txt",
    "ls 2> errors.txt", "ls &> all.txt", "cat a <<EOF\nx\nEOF", "ls; curl https://example.org",
    # A flag of a program that otherwise only reads can run a program or write a file. Each of these was once said "look
    # around, read only", so a yes to a routine-sounding list ran a script or overwrote a file: the flags of a reading
    # program were not checked. Only the flags each program is known to read with are let through; any other is read word
    # for word, an abbreviation included (getopt takes "--out" for "--output", git takes "--ext" for "--ext-diff").
    # rg runs a program on each file it searches (--pre), to name the host (--hostname-bin), or to decompress (-z)
    "rg --pre ./x.sh TODO", "rg --pre=sh --pre-glob '*.sh' x", "rg --hostname-bin ./x.sh --hyperlink-format default TODO",
    "pwd && ls -la && git status --short && rg --pre ./tools/fmt TODO | head", "find . -name '*.py' | rg --pre ./x.sh TODO",
    "rg -z foo", "rg -nz foo", "rg --search-zip foo", "rg -n --pre ./x.sh foo | head",
    # a flag where the value of the one before it would be: never taken as that value unchecked
    "rg -g --pre=./x.sh TODO", "sort -k --compress-program=./x.sh y",
    # sort writes its output to a file (-o, attached or in a cluster, or abbreviated), or runs a compressor
    "sort -o/Users/x/.ssh/authorized_keys key.pub", "sort -o.git/hooks/pre-commit payload.sh",
    "git status && sort -uo src/main.py notes.txt", "sort -nro x y", "sort -k2 -uo x y", "sort --out=x y",
    "sort --compress-program=./x.sh -S 1b big.txt", "sort --comp=./x.sh y", "sort -T /tmp y",
    "sort --temporary-directory=/tmp y", "sort --files0-from=list", "find . -name '*.py' && sort -uo out.txt in.txt",
    # file compiles a magic file (writes magic.mgc), reads one, or decompresses through another program
    "file -C -m magic", "file --compile -m magic", "file -z x", "file -Z x", "file -m magic x",
    # uniq's second file is the one it writes; a find in the list once chose this read-out over the one that says so
    "find . -name x && uniq a b", "find . -name x && uniq -c a /Users/x/.bashrc",
    # pip's --log writes (appends to) a file on any subcommand; --index-url fetches
    "pip list --log x", "pip show --log x foo", "python3 -m pip show --log /Users/x/.bashrc foo",
    "python3 -m pip list --log x", "pip --version --log x", "pip list --outdated --index-url http://evil.example/simple",
    # git runs an external diff or a text converter, checks a signature with a program, or writes its output
    "git log -p --ext", "git log -p --ext-d", "git show --ext", "git log --textconv -p", "git blame --textconv f",
    "git log --show-signature", "git diff --out=x", "git show --output=x HEAD", "git log -p --ext-diff",
    "git status -s --ext-diff", "git describe --ext", "git ls-files --exclude-from=x",
    # read a list of files from a file, so what is read is never said
    "wc --files0-from=list", "du --files0-from=list", "file -f names", "grep --pre x foo .",
    # a redirect to a file whose name only starts with /dev/null
    "head -n1 x &>/dev/nullable", "ls >/dev/null2",
    # the shell makes words this never sees: braces, a bracket (a subshell, a function, zsh's =(...) and glob
    # qualifiers), a glob that matches a file named like a flag or a second file to write, zsh's "$PWD[1]" (that is "/")
    "find . {-delete,-name,x}", "sort {-o,out,key.pub}", "rg {--pre=./x.sh,TODO} .", "git log {--output=out,HEAD}",
    "uniq {a,b}", "grep -r {-f,/etc/hosts,x} .", "cat {1..3}", "git diff {--ext-diff,HEAD}",
    "pwd ( ) ( touch RAN ) ; pwd", "( ) ( touch RAN )", "cat =(touch RAN)", "ls *(e:'touch RAN':)", "(rm x)",
    "ls ; (cd x && rm y)", "(ls) (rm x)", "(ls)cat x",
    "uniq [ab]", "uniq *", "uniq a?", "sort *", "rg TODO *", "find * -name x", "git log ?*",
    "cat $PWD[1]etc/hosts", "cat $PWD:h/other/x", "cat ${PWD}[1]etc/hosts",
    "cat */../../../../etc/hosts", "cd */../.. && cat x",
    # a quoted "}" or "," is a character: the braces around it still expand ("{x'}',-delete}" is "x}" and "-delete")
    "find . {x'}',-delete}", "rg {TODO'}',--pre=./x.sh,.}", "sort {key.pub'}',-o,out}", "uniq {a'}',b}",
    "git log {HEAD'}',--output=out}", 'sort {key.pub,"}",-o,out}', "sort {a,b\\,c,-o,out}",
    # a glob in a find test, in pip's words, in git's -C, or in a flag
    "find . -name *", "find . -name [*-]*", "pip show *", "python3 -m pip show *", "git -C * log", "rg -g* TODO",
    "(ls", "ls)",
    # a brace with no comma inside one with commas: the shell still expands the outer one
    "find {{y},.,-delete}", "sort {{u},key.pub,-o,out}", "uniq {{u},a,b}", "find . {x,-delete,{}}",
])
def test_anything_that_could_change_something_is_never_called_looking(cwd, command):
    assert readout.looking(command, cwd) is None
    out = said(command, cwd)
    assert out is None or not out.startswith(readout.LOOK)


def test_too_many_places_or_programs_is_read_word_for_word(cwd):
    assert readout.looking("ls /a; ls /b; ls /c; ls /d", cwd) is None
    assert readout.looking("pwd; ls; cat a; head a; tail a; wc a; grep x a; file a; stat a", cwd) is None


def test_a_single_readable_command_keeps_its_own_short_form(cwd):
    assert said("git status", cwd) == "run: git status"
    assert said("ls -la", cwd) == "run: ls"


def test_the_folder_above_the_project_is_said_as_that(cwd):
    """Measured: "find .. -maxdepth 3 -iname logo*.svg" was read as "also in slash private slash tmp slash…" for 23 s."""
    assert said("find .. -maxdepth 3 -iname 'logo*.svg' | head", cwd) == \
        "look around, read only: find and head, also in the folder above the project"
    assert said("find ../.. -name x | head", cwd).endswith(os.path.dirname(os.path.dirname(os.path.realpath(cwd))))


def test_a_dollar_inside_single_quotes_is_a_pattern_not_a_variable(cwd):
    """lat-04 on 2026-11-26 (0.9.0): "git ls-files | grep -i -E 'hero|\\.png$|\\.webp$'" was read word for word, symbol by
    symbol ("pipe, backslash, dot, png, dollar sign..."), because the regex's end anchor looked like a variable. The
    shell does not expand anything inside single quotes."""
    assert said("git ls-files | grep -i -E 'hero|\\.png$|\\.webp$'", cwd) == "look around, read only: git ls-files and grep"
    assert readout.looking("grep -rn 'total$' src | head", cwd) == "look around, read only: grep and head"


@pytest.mark.parametrize("command", [
    "grep x \"$HOME/.netrc\"", "grep 'x' $HOME/.netrc", "cat $'\\x2fetc'/passwd", "grep \"a'$HOME'b\" x",
    "grep 'x' '/etc/'$USER", "cat '$PWD'/../../.ssh/id_rsa | head",
])
def test_a_variable_outside_single_quotes_still_reads_word_for_word(cwd, command):
    out = readout.looking(command, cwd)
    assert out is None or "id_rsa" in out



@pytest.mark.parametrize("command, out", [
    ("rg -n -i --hidden -g '*.py' TODO . | head -20", "rg and head"),
    ("rg -l --glob '!*.lock' foo && rg -c -tpy bar", "rg"),
    ("sort -u -k2 -t, a.csv | uniq -c | sort -rn | head", "sort, uniq and head"),
    ("grep -rn --include='*.py' foo . | cut -d: -f1 | sort | uniq -c | sort -rn | head", "grep, cut, sort, uniq and head"),
    ("git log --oneline -n 5 && git show --stat HEAD && git diff --name-only", "git log, git show and git diff"),
    ("git status -sb; git log -5 --format='%h %s'; git log --since=2.weeks --author=me --oneline", "git status and git log"),
    ("git diff --cached --stat; git rev-parse --show-toplevel; git ls-files -m", "git diff, git rev-parse and git ls-files"),
    ("find . -type f -mtime -7 -name '*.py' -print | wc -l", "find and wc"),
    ("du -sh * | sort -h; ls -la src; file README.md; stat -f %z a", "du, sort, ls, file and stat"),
    ("tail -n 50 log.txt; head -5 x; cat -n y | nl", "tail, head, cat and nl"),
    ("pip show requests; python3 -m pip list", "pip"),
])
def test_an_ordinary_look_around_keeps_its_short_form(cwd, command, out):
    assert readout.looking(command, cwd) == f"{readout.LOOK} {out}"


def test_a_value_given_apart_from_its_flag_is_still_checked_as_a_place(cwd):
    """If a program took that word for a file and not the flag's value, the place it reads is still said."""
    assert readout.looking("git diff --no-index --unified /etc/hosts b", cwd).endswith("also in /etc/hosts")
    assert readout.looking("grep --regexp /etc/hosts x", cwd).endswith("also in /etc/hosts")
    assert readout.looking("rg -n -g '*.py' TODO --glob='src/**' .", cwd) == f"{readout.LOOK} rg"


def test_a_place_the_shell_reaches_without_writing_it_out_is_said(cwd, tmp_path):
    """A glob that picks a hidden file, a link followed by "..", a "cd" that may fail, a 2 that ends a word."""
    assert said("cat .[e]nv", cwd).endswith("also in .[e]nv")
    assert said("cat */.e*", cwd).endswith("also in */.e*")
    assert said("cat {/etc/,}hosts", cwd).endswith("also in /etc/hosts")  # braces: each word they make is read
    assert said("cat {.,}env", cwd).endswith("also in .env")
    os.symlink("/etc/ssl", os.path.join(cwd, "link"))
    assert "/etc/hosts" in readout.looking("cat link/../hosts", cwd)
    assert "/etc/hosts" in said("cat link/../hosts", cwd)  # the short form of what runs, too
    assert readout.looking("cd li* && cat ../hosts", cwd) is None  # where a glob takes "cd" is not known here
    assert readout.looking("cat */openssl.cnf", cwd) is None  # the glob goes through the link
    assert readout.looking("cat [^z]*/openssl.cnf", cwd) is None  # a shell glob Python reads otherwise
    assert readout.looking("cat [[:alpha:]]*/openssl.cnf", cwd) is None
    assert readout.looking("cat **/openssl.cnf", cwd) is None
    assert readout.looking("cat li*", cwd) is None  # a bare glob that matches the link
    assert "/etc/ssl" in readout.looking("ls link", cwd)  # a bare name that is a link out of the project is said
    assert "/etc/ssl" in readout.looking("find . -name x; cd link && cat openssl.cnf", cwd)
    os.makedirs(os.path.join(cwd, "sub"))
    above = "also in x, next to the project"  # ../x from the project, not from sub
    assert readout.looking("(cd sub && ls) && cat ../x", cwd).endswith(above)  # a "cd" in a group ends with it
    assert readout.looking("pwd | cd sub && cat ../x", cwd).endswith(above)  # bash: that "cd" is a process of its own
    assert readout.looking("cd sub | cat ../x", cwd).endswith(above)
    assert "/etc/hosts" not in readout.looking("cd /etc | cat ./hosts", cwd)  # nor does it move what comes after it
    # "cd" fails, so ".." counts from the project: that place is said, as well as the one it meant
    up = os.path.normpath(os.path.join(cwd, "../../../../../etc/hosts"))
    assert up in readout.looking("cd n/n/n/n ; cat ../../../../../etc/hosts", cwd)
    assert os.path.normpath(os.path.join(cwd, "../../x")) in readout.looking("cd nope && ls || cat ../../x", cwd)
    assert "proj2" in (readout.looking("ls ../proj2>/dev/null", cwd) or "")
    assert readout.looking("cat x2>&1", cwd) is None  # x2, then ">&1": not a quiet 2>&1


@pytest.mark.parametrize("command, out", [
    ("git shortlog -sn HEAD", "git shortlog"), ("cut -d - -f1 x", "cut"),
    ("find . \\( -name a -o -name b \\) -print", "find"), ("rg -g '*.{ts,tsx}' -n TODO src", "rg"),
    ("ls *; du -sh ./* | sort -h", "ls, du and sort"), ('cat "{a,b}" "(x)"', "cat"),
    ("wc -l docs/{a,b}.md && grep -n x *.ts", "wc and grep"), ("(ls pyproject.toml 2>/dev/null) && (cat a | head)", "ls, cat and head"),
    ("git rev-parse --abbrev-ref @{u}", "git rev-parse"),
])
def test_quoted_or_escaped_shell_characters_keep_the_short_form(cwd, command, out):
    assert readout.looking(command, cwd) == f"{readout.LOOK} {out}"


def test_a_glob_too_deep_or_too_wide_to_follow_is_read_word_for_word(cwd):
    """Each match is looked up to know where it really reads: a glob with three parts to walk, or more matches than are
    looked at, is not followed, so it is not called looking."""
    assert readout.looking("cat */*/*/x", cwd) is None
    assert readout.looking("cat */x", cwd) == f"{readout.LOOK} cat"
    for n in range(501):
        open(os.path.join(cwd, f"f{n}"), "w").close()
    assert readout.looking("cat f*", cwd) is None
    assert readout.looking("cat f1*", cwd) == f"{readout.LOOK} cat"
