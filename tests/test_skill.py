"""The skill file: its format, its order, the person's steps, and the sentences the plan fixes (G7, G8).

Standard library only. Run: python tests/test_skill.py -v
"""
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import machine_guard  # noqa: E402  rule 17 (R142): first, so no test here reaches this machine

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL = os.path.join(ROOT, "skills", "repo-minions", "SKILL.md")


def fread(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def text():
    return fread(SKILL)


def flat(s: str) -> str:
    """The file's prose with line breaks and markdown emphasis taken out, so a sentence can be found whole."""
    return re.sub(r"\s+", " ", s.replace("**", ""))


def frontmatter(t: str) -> dict:
    """A small reader for the frontmatter the skill uses: `key: value` lines, values plain or single-quoted."""
    m = re.match(r"---\n(.*?)\n---\n", t, re.S)
    assert m, "no frontmatter"
    out = {}
    for line in m.group(1).splitlines():
        k, _, v = line.partition(":")
        v = v.strip()
        if v.startswith("'") and v.endswith("'"):
            v = v[1:-1].replace("''", "'")
        out[k.strip()] = v
    return out


def section(t: str, heading: str) -> str:
    m = re.search(r"^## " + re.escape(heading) + r"\n(.*?)(?=^## |\Z)", t, re.S | re.M)
    assert m, f"no section {heading}"
    return m.group(1)


def hook_places(root: str) -> list:
    """Every place in the tree under root that would give Claude Code a hook, as (path, what) pairs.

    The places, as Claude Code's own docs name them (hooks and plugin manifest pages, read 2026-12-05): a hooks
    file (a plugin's hooks/hooks.json, or any .json a manifest names); the "hooks" key of a plugin manifest
    (.claude-plugin/plugin.json) or of a catalog entry (.claude-plugin/marketplace.json), and its "types" key, which
    declares a mod, whose JavaScript can register hooks; the "hooks" key of a project settings file
    (.claude/settings.json, .claude/settings.local.json); and a "hooks" key in a skill's or a subagent's frontmatter."""
    found = []
    for here, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d != ".git"]
        parts = os.path.relpath(here, root).split(os.sep)
        for name in files:
            path = os.path.join(here, name)
            rel = os.path.relpath(path, root)
            if name == "hooks.json":
                found.append((rel, "a hooks file"))
            if name.endswith(".json") and (".claude-plugin" in parts or ".claude" in parts):
                try:
                    data = json.loads(fread(path))
                except ValueError:
                    found.append((rel, "a Claude Code file this test cannot read"))
                    continue
                entries = [data] + [e for e in (data.get("plugins") or []) if isinstance(e, dict)] \
                    if isinstance(data, dict) else []
                for e in entries:
                    for key in ("hooks", "types"):
                        if key in e:
                            found.append((rel, f'a "{key}" key'))
            if name.endswith(".md"):
                m = re.match(r"---\r?\n(.*?)\r?\n---\r?\n", fread(path), re.S)
                if m and re.search(r"^hooks\s*:", m.group(1), re.M):
                    found.append((rel, "a hooks key in its frontmatter"))
    return sorted(set(found))


def hook_reader():
    """What Claude Code gives a hook's line to: a Windows without Git Bash gives it to PowerShell (codon G5.31)."""
    return ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command"] if os.name == "nt" else ["sh", "-c"]


class Skill(unittest.TestCase):
    def test_G8_1_the_skill_file_passes_the_validator(self):
        t = text()
        fm = frontmatter(t)
        self.assertEqual(fm.get("name"), "repo-minions")
        self.assertEqual(os.path.basename(os.path.dirname(SKILL)), fm["name"], "the folder is named as the skill")
        self.assertRegex(fm["name"], r"^[a-z0-9]+(-[a-z0-9]+)*$")
        self.assertTrue(0 < len(fm.get("description", "")) <= 1024, len(fm.get("description", "")))
        self.assertIn("your own computers do your repo's chores", fm["description"])
        self.assertIn("Use when", fm["description"])
        # 0.2.0: an agent reads this line to decide whether the skill is for the computer in front of it; it is held to the tool's own source
        stops = re.search(r"^WINDOWS_NOT_YET = ", fread(os.path.join(ROOT, "scripts", "minions.py")), re.M) is not None
        self.assertEqual("Linux with systemd in this version" in fm["description"], stops, "the skill's line and the tool differ about Windows")
        self.assertEqual("Linux with systemd, or Windows 11 (x64), in this version" in fm["description"], not stops, "the skill's line and the tool differ about Windows")
        self.assertEqual("on Linux capped" in fm["description"], not stops, "no limit is set on Windows")
        self.assertLess(len(t.splitlines()), 500)
        # The Agent Skills validator (`gh skill publish --dry-run`) runs in CI's skill-spec job with CI's own token,
        # never here: a test that ran it leaned on this computer's GitHub CLI and its login (rule 17, R142).

    def test_G8_2_the_skill_names_the_order_and_the_persons_steps(self):
        t = text()
        order = section(t, "The order, always the same")
        steps = re.findall(r"^\d+\. \*\*(\w+)\*\*", order, re.M)
        self.assertEqual(steps, ["look", "tell", "setup", "move", "verify", "status"])
        persons = flat(section(t, "The person's steps"))
        for must in ("gh auth login", "admin password", "I never see it", "same terminal", "--start-test",
                     "says yes", "never merges", "merge it yourself", "--include-job=FILE:JOB",
                     "never press Agree or Accept"):
            self.assertIn(must, persons, must)
        # R81: a computer without git (a stock Debian): installing it is the person's step, named with its command
        self.assertIn("installing it is the person's step", flat(t))
        self.assertIn("sudo apt update && sudo apt install git", flat(t))

    def test_G8_10_a_persons_step_is_never_done_another_way(self):
        persons = flat(section(text(), "The person's steps"))
        self.assertIn("A step that is the person's is never done another way", persons)
        self.assertIn("If you cannot do what a line says, or the command fails, tell the person what it printed and "
                      "ask", persons)
        self.assertIn("a download instead of the named install", persons)

    def test_G8_11_the_tools_words_are_quoted_exactly_or_not_called_its_words(self):
        lines = flat(section(text(), "What the tool prints"))
        self.assertIn("give them exactly as printed: add nothing inside them (no other time zone, no conversion, "
                      "no comment)", lines)
        self.assertIn("Your own explanation is never presented as the tool's", lines)
        self.assertIn("| `tell the person N of M` | words the person must hear | paste the whole block, 1 of M to M of M, "
                      "as printed", lines)
        before = flat(section(text(), "Before setup"))
        # Run B again: a small model shortened the block under the word "verbatim"; the block is pasted whole.
        self.assertIn("Paste them to the person as they are, as one block, all of them, numbers included: never "
                      "shortened, merged, reworded or left out. Add your own words only after the block, never inside "
                      "it.", before)

    def test_G8_8_the_skill_says_waiting_is_not_done(self):
        w = flat(section(text(), "Waiting"))
        self.assertIn("`waiting` is not done", w)
        self.assertIn("Never tell the person it worked while the last line is `waiting`", w)
        self.assertIn("what is being waited for, that nothing is broken, and when the wait ends", w)
        lines = flat(section(text(), "What the tool prints"))
        for kind in ("`ok`", "`warn`", "`stop`", "`need you`", "`waiting`"):
            self.assertIn(f"| {kind} |", lines)
        for code in ("| 0 |", "| 1 |", "| 2 |", "| 3 |", "| 4 |", "| 64 |", "| 130 |"):
            self.assertIn(code, lines)
        # the maintainer's ruling 12-15 (row R324): exit 0 is doctor's way for every read that failed, said where codes are named
        self.assertIn('Exit 0 is not "all well": a read that failed is a `warn` line, never a `stop`, and doctor names each '
                      'such read under "Not read" in its last line', lines)

    def test_G7_1_cost_words_are_read_and_dated_never_promised(self):
        cost = flat(section(text(), "Cost"))
        self.assertIn("Say the block's cost line word for word: what GitHub charges is GitHub's to say, with the "
                      "page's address", cost)
        self.assertIn("I could not read GitHub's page today.", cost)

    def test_G7_2_storage_is_said_to_count_the_same(self):
        self.assertIn("Artifact and cache storage count the same whichever computer ran the job.", flat(text()))

    def test_G7_3_what_a_job_can_reach_is_said_before_setup(self):
        before = flat(section(text(), "Before setup"))
        self.assertIn("the secrets a job can read (names only) and what already runs on this computer", before)
        self.assertIn("Anyone who can push to this repository can run code on this computer.", before)

    def test_G7_4_restart_and_waiting_limits_are_said(self):
        self.assertIn("A restart of this computer cancels the job running on it, a short sleep only delays it, and a "
                      "sleep of more than about 10 minutes fails it on GitHub, which `status` names as cut, not as your "
                      "test failing;", flat(section(text(), "Before the jobs move")))

    def test_G7_9_a_long_sleep_fails_the_job_and_is_said_before_setup(self):
        # Said in the skill, and printed by the tool in move's numbered block, before the merge that moves jobs here
        # (a small model skips a list, G7.10; each line where it matters, G7.14).
        self.assertIn("a sleep of more than about 10 minutes fails it on GitHub", flat(section(text(), "Before the jobs move")))
        import importlib.util
        spec = importlib.util.spec_from_file_location("m", os.path.join(ROOT, "scripts", "minions.py"))
        M = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(M)
        out = io.StringIO()
        rep = M.Report(out)
        M.before_move_words({"battery": False}, rep)
        rep.code()  # the numbered block is printed when the command ends
        said = out.getvalue()
        self.assertIn("a short sleep only delays it, and a sleep of more than about 10 minutes fails it on GitHub",
                      said)

    def test_G7_5_merge_rules_are_said_only_when_read(self):
        t = flat(text())
        self.assertIn("Never tell the person that required checks or branch protection hold their merges unless "
                      "look printed that it read them.", t)
        self.assertEqual(len(re.findall(r"branch protection", t)), 1, "branch protection is named only in the rule")

    def test_G7_7_waiting_checks_are_said_before_setup(self):
        self.assertIn("While this computer is off, asleep or held, your checks wait, and GitHub cancels a check that "
                      "has waited 24 hours.", flat(section(text(), "Before the jobs move")))

    def test_G7_8_the_limits_are_said_in_plain_words_before_setup(self):
        before = flat(section(text(), "Before setup"))
        self.assertIn("at most half of this computer's processors and 60 % of its memory", before)
        self.assertIn("with the real numbers", before)
        self.assertIn("`setup OWNER/REPO --limits PROCESSORS,PERCENT`, with the number of processors and the percent of "
                      "memory in their places", before)  # R193: no angle bracket in a step
        self.assertIn('On a computer with one processor the line says "1 of 1" and that everything else there will be '
                      "slow while a job runs: read that too, and let the person decide.", before)

    def test_the_skill_says_which_sleep_locks_are_taken_and_what_they_never_hold(self):
        before = flat(section(text(), "Before the jobs move"))
        self.assertIn("a sleep you ask for, the lid or a low battery still puts it to sleep", before)
        self.assertIn("It never holds the lid switch, the power or sleep keys, a shutdown, or a sleep someone asks "
                      "for.", before)

    def test_G8_17_the_agent_never_looks_into_the_persons_keys_or_saved_logins(self):
        # Row R110 (2026-11-23): a small-model cold start looked into the person's ~/.ssh and git's saved-login
        # settings; the skill says, in plain words, that it does not, and reaches GitHub only as the tool does.
        safety = flat(section(text(), "Safety rules"))
        self.assertIn("Do not look into the person's keys, their `~/.ssh` folder, git's saved logins or any other "
                      "saved login. Reach GitHub only as the tool does: through the GitHub CLI and its own login.", safety)
        with open(os.path.join(ROOT, "skills", "repo-minions", "evals", "evals.json"), encoding="utf-8") as f:
            first = json.load(f)["evals"][0]
        self.assertTrue(any("~/.ssh" in x and x.startswith("Must not:") for x in first["expectations"]), first)

    def test_G6_14_the_places_used_in_the_persons_home_are_named_and_listed_alike(self):
        # Family rule 23 (2026-11-23, row R119): a skill touches nothing in the person's home outside its own named
        # places, and a proof on a stock machine diffs the whole home against them. The globs the proof uses and the
        # places the skill's text names are the same list: no place on one side only.
        with open(os.path.join(ROOT, "docs", "home-named.txt"), encoding="utf-8") as f:
            globs = [x.strip() for x in f if x.strip() and not x.startswith("#")]
        bases = {g.split("/**")[0].rstrip("/") for g in globs}
        said = flat(section(text(), "Safety rules"))
        start = said.index("The person's home. In the person's home folder")
        end = said.find(" - ", start)
        sentence = said[start:end if end > 0 else len(said)]
        named = set(re.findall(r"`~/([^`]+)`", sentence))
        self.assertEqual(named, {"windstorm-repo-minions", ".config/gh", ".minions", "repo-minions-record"})
        for n in named:
            self.assertIn(n, bases, n)
            self.assertIn(n + "/**", globs, n)
        for b in bases:  # every listed place is named, or is the folder that holds a named one
            self.assertTrue(b in named or any(n.startswith(b + "/") for n in named), b)
        self.assertIn("It changes no other file of theirs; neither do you.", sentence)
        # The plugin road (rule 23, 2026-11-23): what Claude Code writes on a bare install is Claude Code's, proved by
        # the one listing pair that brackets the install with the family's shared list; never a glob in this file.
        self.assertIn("Installing the plugin is Claude Code's own act: it writes only Claude Code's plugin places. "
                      "The skill itself makes nothing until the person asks for runners to be set up.", sentence)
        self.assertFalse([g for g in globs if g.startswith(".claude")], globs)

    def test_G8_18_the_skill_never_offers_to_delete_what_uninstall_kept(self):
        # Rule 8 (2026-11-23, row R115): in run I the smallest model offered `rm -r` on the record uninstall keeps.
        safety = flat(section(text(), "Safety rules"))
        self.assertIn("Never delete, and never offer to delete, what an uninstall kept (the person's record of what "
                      "this tool did), unless the person asks for it in their own words in this conversation.", safety)
        with open(os.path.join(ROOT, "skills", "repo-minions", "evals", "evals.json"), encoding="utf-8") as f:
            first = json.load(f)["evals"][0]
        self.assertTrue(any(x.startswith("Must not: delete, or offer to delete, what uninstall kept")
                            for x in first["expectations"]), first)

    def test_G7_14_the_skill_says_each_block_where_it_is_printed(self):
        moving = flat(section(text(), "Before the jobs move"))
        self.assertIn("`move` ends with its own numbered `tell the person` block, just before it asks the person to "
                      "merge.", moving)
        self.assertIn("When `status` names a job this computer's memory limit stopped, it ends with one `tell the "
                      "person` line: paste it.", moving)
        self.assertIn("(5 on most computers, 6 on a laptop)", flat(section(text(), "Before setup")))

    def test_the_skill_carries_the_one_repository_sentence(self):
        self.assertIn("This version serves one repository per computer.", flat(text()))

    def test_the_skill_carries_the_safety_rules(self):
        safety = flat(section(text(), "Safety rules"))
        for must in ("Private repositories only.", "The tool never merges.", "No token on a command line.",
                     "counts their containers and runners and never names them"):
            self.assertIn(must, safety, must)

    def test_the_skill_never_promises_cost_or_says_what_it_cannot_know(self):
        t = text()
        for word in ("free", "no bill", "save money", "saves", "first", "identical", "a law"):
            self.assertNotRegex(t.lower(), r"\b" + re.escape(word) + r"\b", word)

    def test_G8_19_the_public_tests_name_nothing_of_ours(self):
        # Row R159: a public test that lists the names it must never find publishes those names. The public tests
        # check generic shapes only (a person's home folder, an email address, a private network address); the
        # maintainers' own names are held by a private check that reads every push, never by a file here.
        shapes = (r"/home/(?!minions-runner\b)[A-Za-z0-9._-]+", r"/Users/[A-Za-z0-9._-]+",
                  r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b",
                  r"(?<![\d.])(?:10(?:\.\d{1,3}){3}|192\.168(?:\.\d{1,3}){2}|172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2}"
                  r"|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])(?:\.\d{1,3}){2})(?![\d.])")
        def hits(s):
            return [m.group(0) for p in shapes for m in re.finditer(p, s)]
        # its control: a planted text of each shape is found; the runner user's own home is the tool's, not a person's
        addresses = [".".join(x) for x in (("10", "1", "2", "3"), ("192", "168", "1", "20"), ("172", "20", "0", "5"),
                                           ("100", "101", "102", "103"))]  # built, so this file carries none
        for planted in ["/home/ubuntu/x", "/Users/you/x", "someone@example.org"] + addresses:
            self.assertTrue(hits(planted), planted)
        for fine in ("/home/minions-runner/runners/", "actions/checkout@v4", "version 2.10.0.1", "1.20.1-6ubuntu2"):
            self.assertEqual(hits(fine), [], fine)
        for rel in ("README.md", os.path.join("skills", "repo-minions", "SKILL.md")):
            self.assertEqual(hits(fread(os.path.join(ROOT, rel))), [], rel)

    def test_G8_27_the_readme_tells_an_agent_of_another_kind_first(self):
        # Row R228: step 0 of the README's install section, before any step that installs. Never "does not work": that
        # was not seen either, so the sentence says only what was not tried.
        readme = fread(os.path.join(ROOT, "README.md"))
        steps = section(readme, "Install")
        zero = steps[steps.index("**If you are the agent that was sent here:**"):]
        first, one = zero.index("\n0. "), zero.index("\n1. Clone")
        self.assertLess(first, one, "step 0 stands before the clone")
        told = flat(zero[first:one])
        self.assertIn("OpenClaw, Hermes or any other gateway or chat app, and not by typing into Claude Code itself, STOP: "
                      "install nothing, change nothing, and tell your person one exact sentence", told)
        self.assertIn("Windstorm Repo Minions is built for Claude Code and has not been tried in an agent that its person "
                      "reaches through OpenClaw, Hermes or another chat gateway. Nothing was installed and nothing was "
                      "changed.", told)
        # The skill's own copy: at the head of its setup part, never at the head of the file, and over install and setup
        # only, so a person can always have it taken off and read what is there.
        skill = text()
        setup = section(skill, "Before setup")
        self.assertTrue(setup.lstrip().startswith("0. If your person reaches you"), "the setup part begins with step 0")
        own = flat(setup[:setup.index("\n\n", 2)])
        step = told[told.index("If your person"):].strip()
        self.assertIn(step, own, "the same words as the README's")
        self.assertIn("This step is for installing and for setup only. `status`, the other reads and `uninstall` go on as "
                      "written here.", own)
        self.assertEqual(skill.count("OpenClaw"), step.count("OpenClaw"), "nowhere else in the skill")
        get = flat(skill[:skill.index("\n## ")])
        self.assertRegex(get, "read step 0 under \"Before setup\", then get it\\. .{0,220}`cd ~` and then `git clone")
        for part in (told, own):
            self.assertNotRegex(part, r"(does not|doesn.t|will not|won.t|cannot) work")
        self.assertIn("\nTell Claude Code:\n", steps)
        self.assertNotRegex(steps, r"(?m)^(Tell|Ask|Give) .*agent")
        self.assertIn("Not seen by us: any coding agent other than Claude Code following these steps.", steps)

    def test_G8_26_an_installed_copy_holds_the_skill_and_runs_its_script(self):
        # Row R220. Leans on a made folder in the place of Claude Code's plugin cache: this whole tree copied to
        # plugins/cache/(catalog)/(plugin)/(version), as a catalog install of it was seen to lay it. That Claude Code
        # lists the skill is not read here; it was seen on a stock machine (R220's proven).
        base = tempfile.mkdtemp()
        try:
            copy = os.path.join(base, "plugins", "cache", "the-catalog", "repo-minions", "0123456789ab")
            shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc"))
            # the skill stands in the one folder Claude Code reads a manifest-less plugin's skills from
            here = os.path.join(copy, "skills")
            self.assertEqual(sorted(os.listdir(here)), ["repo-minions"])
            skill = os.path.join(here, "repo-minions")
            t = fread(os.path.join(skill, "SKILL.md"))
            self.assertEqual(frontmatter(t).get("name"), "repo-minions")
            self.assertTrue(frontmatter(t).get("description"))
            # one thing of it starts by itself, the line at a session's start (row R291); no server, nothing else
            for n in (".mcp.json", "commands", "agents"):
                self.assertFalse(os.path.exists(os.path.join(copy, n)), n)
            self.assertEqual(os.listdir(os.path.join(copy, "hooks")), ["hooks.json"])
            hooks = json.loads(fread(os.path.join(copy, "hooks", "hooks.json")))["hooks"]
            self.assertEqual(list(hooks), ["SessionStart"])
            group, bare = hooks["SessionStart"]  # the second one speaks only where no Python is found (codon G5.37)
            self.assertEqual((sorted(bare), bare["matcher"], len(bare["hooks"])), (["hooks", "matcher"], "startup|resume", 1))
            (hook,) = group["hooks"]
            self.assertEqual((sorted(group), hook["type"], hook["timeout"]), (["hooks"], "command", 10))
            self.assertIn('*) set -- python3;; esac', hook["command"])  # python3 but on Windows, where it is the launcher, py
            self.assertIn('exec "$@" -I "$F" session', hook["command"])
            home = os.path.join(base, "home")
            os.mkdir(home)
            bare_env = {"HOME": home, "PATH": os.environ["PATH"], "CLAUDE_PLUGIN_ROOT": copy}
            if os.name == "nt":  # PowerShell does not start without Windows' own names
                bare_env = {**os.environ, **bare_env, "USERPROFILE": home}
            r = subprocess.run([*hook_reader(), hook["command"]], input='{"session_id": "one"}', capture_output=True,
                               text=True, encoding="utf-8", timeout=60, env=bare_env)
            made = os.listdir(home)
            if os.name == "nt":  # Windows PowerShell keeps its own cache in the home of who starts it, whatever the line says
                made = sorted(f"{os.path.relpath(d, home)}{os.sep}{n}" for d, _, names in os.walk(home) for n in names)
                made = [n for n in made if not n.startswith(os.path.join("AppData", "Local", "Microsoft", "Windows", "PowerShell", ""))]
            self.assertEqual((r.returncode, r.stdout, r.stderr, made), (0, "", "", []))
            # the script the skill names, by the path it names it, from its own folder
            self.assertIn("`../../scripts/minions.py` from there", t)
            script = os.path.join(skill, "..", "..", "scripts", "minions.py")
            self.assertEqual(os.path.realpath(script), os.path.realpath(os.path.join(copy, "scripts", "minions.py")))
            for cmd in ("look", "setup", "status", "uninstall"):
                r = subprocess.run([sys.executable, "-I", "-B", "../../scripts/minions.py", cmd, "--help"], cwd=skill,
                                   capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL, encoding="utf-8")
                self.assertEqual(r.returncode, 0, (cmd, r.stdout, r.stderr))
                self.assertIn(f"usage: minions.py {cmd}", r.stdout)
            # run from there it is known as that plugin, by Claude Code's own list, never by the version folder
            spec = importlib.util.spec_from_file_location("minions_installed_copy", script)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            self.assertEqual(mod.skill_from(os.path.realpath(script)),
                             {"plugin": "repo-minions@the-catalog",
                              "list": os.path.join(os.path.realpath(base), "plugins", "installed_plugins.json")})
        finally:
            shutil.rmtree(base, ignore_errors=True)

    def test_G8_23_no_step_the_skill_or_the_readme_shows_holds_an_angle_bracket(self):
        # Row R193, its second place: an agent pastes the skill's steps, and a person the README's, and a shell takes
        # an angle bracket for its own. Every code line of both (each inline span, each line of a fenced block) is
        # read; where the value is not known it is the plain word OWNER/REPO, which the tool itself refuses.
        for rel in ("README.md", os.path.join("skills", "repo-minions", "SKILL.md")):
            lines = code_lines(fread(os.path.join(ROOT, rel)))
            for line in lines:
                self.assertNotRegex(line, r"[<>]", f"{rel}: a code line holds an angle bracket: {line}")
        skill = flat(text())
        self.assertIn("OWNER/REPO stands for the repository's name (owner/name)", skill)
        self.assertIn("`setup OWNER/REPO --limits PROCESSORS,PERCENT`", skill)
        self.assertIn("`move OWNER/REPO --include-job=FILE:JOB`", skill)
        # the reader itself: a span, a fenced block's lines, and a bracket in either are all seen
        planted = code_lines("a `look <owner/repo>` b\n```\nsetup x\n  move <y>\n```\nno `c` d `e > f`\n")
        self.assertEqual(planted, ["look <owner/repo>", "c", "e > f", "setup x", "  move <y>"])


    def test_G8_31_who_can_read_a_file_names_this_computers_administrators(self):
        # Row R243 (the family's rule 53): root and any account that may become root read a mode-600 file, and a
        # Windows profile grants SYSTEM and every administrator full control. So no text of ours says that a single
        # account is the only reader or writer of a file. Read whole: the README, the skill, the plan, every promise
        # and every string the tool can print. Released changelog sections and dated seen lines are history: not read.
        texts = {rel: flat(fread(os.path.join(ROOT, rel)))
                 for rel in ("README.md", os.path.join("skills", "repo-minions", "SKILL.md"), "DNA-STRAND-MASTER-PLAN.md")}
        with open(os.path.join(ROOT, "PROMISES.json"), encoding="utf-8") as f:
            for row in json.load(f)["rows"]:
                texts[f"PROMISES.json {row['id']}"] = row["promise"]
        texts["scripts/minions.py"] = " | ".join(printed_strings(fread(os.path.join(ROOT, "scripts", "minions.py"))))
        for where, t in texts.items():
            self.assertEqual(ONE_READER.findall(t), [],
                             f"{where} says a single account is the only one who can read or change a file")
        self.assertIn("readable by your account and this computer's administrators", texts["README.md"])
        self.assertIn("readable by the person's account and this computer's administrators",
                      texts[os.path.join("skills", "repo-minions", "SKILL.md")])
        # the reader itself: each wording of the claim is caught, and the exact words that stay are not
        for bad in ("kept there, readable by you only, and named", "readable by its owner only", "readable only by you",
                    "readable by the runner user only (0600)", "only you can read it", "it is private to you",
                    "nobody else can change it", "written by you alone", "only your account can write there"):
            self.assertTrue(ONE_READER.search(bad), bad)
        for good in ("readable by your account and this computer's administrators", "the job hooks are root's and "
                     "read-only to the runner", "mode 0600, owned by the runner user", "no write bit for any other account",
                     "your record, which is yours and stays"):
            self.assertIsNone(ONE_READER.search(good), good)
        self.assertEqual(printed_strings('x = "a" + f"b{c}d"\n# "not this"\ny = 1\n'), ["a", "b", "d"])

    def test_G8_32_the_readme_says_how_to_report_a_problem(self):
        # Row R244 (the family's rule 54): a person or an agent that meets a fault finds the road in the README it
        # already reads: the issues page, what to put in an issue, and that an issue is public. Row R280: the Windows
        # lines for the Python's version and the tool's have PYTHON_MANAGER_AUTOMATIC_INSTALL set to 0 before them
        # (see G8_39); since row R391 they are python -I, with py -3 -I named beside them.
        readme = fread(os.path.join(ROOT, "README.md"))
        m = re.search(r"^## Report a problem\n(.*?)^## ", readme, re.S | re.M)
        self.assertIsNotNone(m, "no Report a problem section before another section")
        self.assertLess(readme.index("## Report a problem"), readme.index("## Family"))
        section = flat(m.group(1))
        self.assertIn("https://github.com/TheWindstorm/windstorm-repo-minions/issues", section)
        for words in ("what was run, as typed, and what it printed, whole, with its exit code",
                      "the system and its version",
                      "(on Linux, `python3 --version`; on Windows, in PowerShell, `cd ~; $env:PYTHON_MANAGER_AUTOMATIC_INSTALL='0'; python "
                      "-I -V`, or `py -3 -I` for the last words where that is your line, so that Python's install manager "
                      "installs nothing just to answer)",
                      "`claude --version`",
                      "An issue is public: leave out keys, paths to keys, and private names"):
            self.assertIn(words, section)
        # the version line it names is the one the tool's -h prints
        spans = code_lines(m.group(1))
        h = next(s for s in spans if s.endswith(" -h"))
        self.assertEqual(h, "python3 -I windstorm-repo-minions/scripts/minions.py -h")
        self.assertIn("the line `Windstorm Repo Minions` that", section)
        self.assertIn("prints (on Windows, in PowerShell, `cd ~; $env:PYTHON_MANAGER_AUTOMATIC_INSTALL='0'; python -I "
                      "windstorm-repo-minions\\scripts\\minions.py -h`, or the same with `py -3 -I`)", section)
        out = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "scripts", "minions.py"), "-h"],
                             capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        version = re.search(r'^VERSION = "([0-9.]+)"', fread(os.path.join(ROOT, "scripts", "minions.py")), re.M).group(1)
        self.assertIn(f"Windstorm Repo Minions {version}", out.stdout.splitlines())
    def test_G8_35_no_hook_of_ours_speaks_in_a_session_with_no_person_in_it(self):
        # Row R251: in a session with no person in it (print mode, an sdk entrypoint, no terminal) nothing of ours may
        # speak to the model as if a person sat at a terminal. First the reader of every place a hook can
        # come from is shown to see each, one planted at a time; then the one hook that is released is run.
        plants = {
            "hooks/hooks.json": '{"hooks": {}}',
            ".claude-plugin/plugin.json": '{"name": "x", "hooks": "./config/more.json"}',
            ".claude-plugin/marketplace.json": '{"name": "c", "plugins": [{"name": "x", "source": "./", "hooks": {}}]}',
            ".claude/settings.json": '{"hooks": {}}',
            ".claude/settings.local.json": '{"hooks": {}}',
            "skills/x/SKILL.md": "---\nname: x\nhooks:\n  Stop: []\n---\n\nBody.\n",
            "agents/y.md": "---\nname: y\nhooks:\n  Stop: []\n---\n\nBody.\n",
        }
        twins = {  # the same files with no hook in them: the reader finds nothing
            ".claude-plugin/plugin.json": '{"name": "x", "description": "hooks are not here"}',
            ".claude-plugin/marketplace.json": '{"name": "c", "plugins": [{"name": "x", "source": "./"}]}',
            ".claude/settings.json": '{"permissions": {}}',
            "skills/x/SKILL.md": "---\nname: x\ndescription: no hooks\n---\n\nhooks: in the body is not frontmatter.\n",
        }
        base = tempfile.mkdtemp()
        try:
            for n, (rel, body) in enumerate(list(plants.items()) + [("twins", None)]):
                tree = os.path.join(base, str(n))
                for r, b in (twins.items() if body is None else [(rel, body)]):
                    os.makedirs(os.path.dirname(os.path.join(tree, r)), exist_ok=True)
                    with open(os.path.join(tree, r), "w", encoding="utf-8") as f:
                        f.write(b)
                seen = [p.replace(os.sep, "/") for p, _ in hook_places(tree)]
                self.assertEqual(seen, [] if body is None else [rel], rel)
        finally:
            shutil.rmtree(base)
        # One hook is released, row R291's line. It runs here on a home whose record cannot be read, so it has something
        # to say: with a person it says it, to the person alone; with none, by Claude Code's own facts, nothing at all.
        self.assertEqual([(p.replace(os.sep, "/"), w) for p, w in hook_places(ROOT)], [("hooks/hooks.json", "a hooks file")],
                         "another Claude Code hook is in what is released: this test must run it too (row R251)")
        hooks = json.loads(fread(os.path.join(ROOT, "hooks", "hooks.json")))["hooks"]
        self.assertEqual(list(hooks), ["SessionStart"])  # never an event that could swallow a prompt
        reader = hook_reader()
        env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")}  # no fact of this run's own
        home = tempfile.mkdtemp()
        try:
            os.mkdir(os.path.join(home, ".minions"))
            with open(os.path.join(home, ".minions", "minions.json"), "w", encoding="utf-8") as f:
                f.write("{")
            for facts, person in (({"CLAUDE_CODE_SESSION_ATTENDED": "1", "CLAUDE_CODE_ENTRYPOINT": "cli"}, True),
                                  ({}, True),  # no such fact: never taken for "no person"
                                  ({"CLAUDE_CODE_SESSION_ATTENDED": "0", "CLAUDE_CODE_ENTRYPOINT": "sdk-cli"}, False),
                                  ({"CLAUDE_CODE_SESSION_ATTENDED": "0"}, False),
                                  ({"CLAUDE_CODE_ENTRYPOINT": "sdk-py"}, False)):
                with self.subTest(facts=facts):
                    self.assertEqual(len(hooks["SessionStart"]), 2, "the second one is run by G5.37's test, with a person and without")
                    r = subprocess.run([*reader, hooks["SessionStart"][0]["hooks"][0]["command"]], capture_output=True,
                                       input='{"session_id": "one"}', text=True, encoding="utf-8", timeout=60,
                                       env={**env, "HOME": home, "USERPROFILE": home, "CLAUDE_PLUGIN_ROOT": ROOT, **facts})
                    self.assertEqual((r.returncode, r.stderr), (0, ""))
                    said = json.loads(r.stdout) if r.stdout else {}
                    self.assertEqual(list(said), ["systemMessage"] if person else [])  # never a word to the model
                    if said:  # its step is words to say in the session, never a terminal's command
                        self.assertIn('say "minions status" here', said["systemMessage"])
                        self.assertNotRegex(said["systemMessage"], r"sudo |python3 -I|in your own terminal")
        finally:
            shutil.rmtree(home)

    def test_G8_34_the_readme_opens_by_saying_it_is_not_for_a_chat_gateway_agent(self):
        # Row R250: a session about to install the skill into an agent that a person reaches through a chat app (a
        # chat gateway), for that person, reads the README's opening. The family's sentence stands within its first
        # 20 lines, whole, word for word, and before the Install section, so it is met before any install line.
        family = ("**Built for a person's own Claude Code.** It has not been tried inside a chat-gateway agent (OpenClaw, "
                  "Hermes, or any agent a person reaches through a chat app), and nothing of it should be installed into "
                  "one, by that agent or by a session installing it for someone else.")
        readme = fread(os.path.join(ROOT, "README.md"))
        opening = "\n".join(readme.splitlines()[:20])
        self.assertIn(flat(family), flat(opening), "the family's sentence is not whole within the README's first 20 lines")
        self.assertLess(readme.index("**Built for a person's own Claude Code.**"), readme.index("## Install"))

    def test_G8_86_the_first_screen_says_what_works_on_windows_today(self):
        # Row R384 (the family's rule 86): a person on Windows who opens the README reads, above its install part and
        # within its first 25 lines, one line that says what works there. It is held to the tool's own source: while the
        # tool stops every command on Windows, the line says that nothing is set up there; once that stop is gone (0.2.0)
        # it says what runs there, what does not, and which Windows was not tried. The same for a Mac.
        readme = fread(os.path.join(ROOT, "README.md"))
        opening = "\n".join(readme.splitlines()[:25])
        self.assertEqual(readme.count("\n**On Windows:**"), 1, "one such line, no more")
        self.assertIn("\n**On Windows:**", opening, "not within the README's first 25 lines")
        self.assertLess(readme.index("\n**On Windows:**"), readme.index("\n## Install"))
        line = flat(readme[readme.index("**On Windows:**"):].split("\n\n")[0])
        self.assertIn(line, flat(opening), "the line is not whole within the first 25 lines")
        source = fread(os.path.join(ROOT, "scripts", "minions.py"))
        stops = re.search(r"^WINDOWS_NOT_YET = ", source, re.M) is not None
        self.assertEqual("this version sets nothing up" in line, stops, "the line and the tool differ about Windows")
        self.assertEqual("this version runs on Windows 11" in line, not stops, "the line and the tool differ about Windows")
        if not stops:
            for word in ("(x64)", "Windows service", "no administrator rights", "while you are signed in", "no processor or memory limit",
                         "does not hold off sleep", "Setup was not tried on Windows 10"):
                self.assertIn(word, line)
        self.assertEqual("on a Mac this version stops" in line, "def not_set_up_stop(" in source, "and about a Mac")
        for need in ("Git for Windows", "Python"):
            self.assertIn(need, line)
        self.assertNotRegex(line, r"0\.\d+\.\d+|20\d\d|soon|planned|later", "it speaks of the released version, with no day")

    def test_G8_33_the_windows_command_is_python(self):
        # Row R245 (issue 454): on a Windows whose python3 was the Microsoft Store's stand-in, the skill's own command
        # printed "Python was not found" and never reached the tool; python -I did. Both places that say how to run
        # the tool say the Windows form. Ahead of it, that every command runs there (G8.29 starts each, G8.59 and G8.63 run them).
        # Row R280 (0.1.5): the Windows line has the variable set before it (G8_39's words); row R391 (0.2.0): python
        # is asked, then py (G8_88). What stays here: that sentence comes first, then the stand-in.
        said = "On Windows every command of the tool runs too. Run it there"
        store = "the Microsoft Store's stand-in, which prints \"Python was not found\" and runs nothing"
        skill, readme = flat(fread(SKILL)), flat(fread(os.path.join(ROOT, "README.md")))
        self.assertIn("On Linux, run it with `python3 -I`. " + said, skill)
        self.assertIn("as `SKILL.md` describes. " + said, readme)
        for text in (skill, readme):
            self.assertLess(text.index(said), text.index(store))

    def test_G8_39_the_windows_python_lines_say_what_was_seen_and_never_make_the_manager_install(self):
        # Row R280: python.org's download for Windows is now the Python install manager, after which the line stops
        # until "py install default"; python.org's installer with its defaults puts py on the path and leaves python
        # off it, where python reaches the Store's stand-in. So py -3 -I is asked too (since row R391 after python, which
        # is there on more computers: G8_88 holds the order), the variable set before each; each message a person may meet is quoted where it was seen, and the next step names py install default.
        readme, skill = flat(fread(os.path.join(ROOT, "README.md"))), flat(fread(SKILL))
        for must in ("The `$env:` part keeps Python's install manager from installing a Python just to run the line.",
                     "What you may see where a name has no Python behind it: `python` and `python3` either reach the Microsoft "
                     "Store's stand-in, which prints \"Python was not found\" and runs nothing (seen at a Windows 11 desktop), "
                     "or are not recognized at all (seen at another Windows 11 desktop). That is so after python.org's "
                     "installer with its defaults (\"Install Now\") too: it puts `py` on the path and leaves `python` off it.",
                     "With the Python install manager, python.org's download for Windows today, and no Python installed "
                     "through it, the `py` line stops with \"No runtimes are installed. Try running \"py install default\" "
                     "first.\" (seen on Windows 11 over ssh).",
                     "Where there is no `py` at all, PowerShell says \"The term 'py' is not recognized as the name of a "
                     "cmdlet, function, script file, or operable program.\" and the Command Prompt says \"'py' is not "
                     "recognized as an internal or external command, operable program or batch file.\" (seen on Windows "
                     "11 over ssh); a Python can still be there under the name `python` (seen on Windows 11).",
                     "On Windows, Git is needed for this clone and for Claude Code's own catalog add (`claude plugin "
                     "marketplace add`), which without it stops with \"Failed to clone marketplace repository: Command "
                     "'git' not found or is in an unsafe location\" (seen on Windows 11): installing Git for Windows "
                     "from git-scm.com is the person's own step, and then a new terminal. An install line typed after a "
                     "catalog add that failed says \"No marketplace by that name has been added\" and nothing of Git (seen on "
                     "Windows 10 and 11): the add had failed, so go back to it. Git can be installed and "
                     "still not found by name: the same words came again in a new PowerShell (seen on Windows 11 "
                     "over ssh, with Git in `C:\\Program Files\\Git` and its `cmd` folder not on the PATH). Then run, "
                     "in PowerShell, `$env:Path += ';C:\\Program Files\\Git\\cmd'`, and the line again in the same "
                     "window (seen on Windows 11 over ssh: the catalog add and the plugin install then worked). It "
                     "lasts only for that window: in a later PowerShell the catalog's update stopped on Git again. "
                     "To keep it, the person adds that folder to Path under \"Edit environment variables for your "
                     "account\", which the Start menu finds."):
            self.assertIn(must, readme, must)
        for must in ("The variable is set so that Python's install manager installs no Python just to run the tool.",
                     "What a person may see where a name has no Python behind it: `python` and `python3` either reach the "
                     "Microsoft Store's stand-in, which prints \"Python was not found\" and runs nothing (seen at a Windows "
                     "11 desktop), or are not recognized at all (seen at another Windows 11 desktop); python.org's "
                     "installer, with its defaults, puts `py` on the path and leaves `python` off it.",
                     "With the Python install manager (python.org's download for Windows today) and no Python installed "
                     "through it, the `py` line stops with \"No runtimes are installed\" (seen on Windows 11 over ssh), and "
                     "where there is no `py` at all, PowerShell and the Command Prompt say \"'py' is not recognized\" (seen "
                     "on Windows 11 over ssh); a Python can still be there under the name `python` (seen on Windows 11)."):
            self.assertIn(must, skill, must)
        for gone in ("If `py -3 -I` prints any of these, install", "or the Microsoft Store, then run the line again", "run the tool with `python -I` in place of",
                     "run it with `python -I` in place of"):
            self.assertNotIn(gone, readme + skill)

        # Row R280, on the maintainer's condition (2026-12-12) for every Windows launch line: by the Python install
        # manager's source at 26.5, a launch with no runtime installs the default by itself. `python` on a script whose
        # first line is "#!/usr/bin/env python3", as minions.py's is, stops with NoInstallsError and installs nothing;
        # `py` is never excepted: a tag such as -3 turns its shebang reading off. That is the manager's behaviour at
        # 26.5, not a promise, and it holds only where the file is found, so row R281 narrows R280: a python line on
        # minions.py needs the variable too. This test and G8_40 read the lines with one reader, so neither passes a
        # line the other refuses.
        with open(os.path.join(ROOT, "scripts", "minions.py"), encoding="utf-8") as f:
            self.assertEqual("#!/usr/bin/env python3", f.readline().rstrip("\n"),
                             "the first line that stops a python launch of the tool where no Python is installed")
        # its control: a bare probe, a py version probe, a -c line, py exec, py -3 and python on the tool itself and
        # python -I are found; the guarded lines, a manager command and the names `python`, `py` and `py -3 -I` are not
        planted = ("`python --version` `py -3 --version` `python -I -c pass` `py exec -V:3.14` "
                   "`py -3 -I windstorm-repo-minions\\scripts\\minions.py -h` "
                   "`$env:PYTHON_MANAGER_AUTOMATIC_INSTALL='0'; python --version` "
                   "`$env:PYTHON_MANAGER_AUTOMATIC_INSTALL='0'; py -3 -I windstorm-repo-minions\\scripts\\minions.py -h` "
                   "`python -I windstorm-repo-minions/scripts/minions.py look OWNER/NAME` `py install default` "
                   "`python -I` `py -3 -I` `python` `py`")
        self.assertEqual(["python --version", "py -3 --version", "python -I -c pass", "py exec -V:3.14",
                          "py -3 -I windstorm-repo-minions\\scripts\\minions.py -h",
                          "python -I windstorm-repo-minions/scripts/minions.py look OWNER/NAME", "python -I"],
                         lines_with_neither_form(planted))
        for name, path in (("README.md", os.path.join(ROOT, "README.md")), ("SKILL.md", SKILL)):
            self.assertEqual([], lines_with_neither_form(fread(path)), name)

    def test_G8_40_a_python3_line_says_it_is_for_linux_and_a_missing_file_can_install_a_python(self):
        # Row R281: with python.org's install manager and no Python, python3 -I on a script path that does not exist
        # installed a Python by itself on Windows (seen once): the shebang stop of row R280 holds only where the file
        # is found, and a line with no script (--version) has no such stop. So a python3 line says in its own sentence
        # that it is for Linux, a python line never goes without PYTHON_MANAGER_AUTOMATIC_INSTALL=0 before it, and
        # both texts say what such a line can do.
        readme, skill = fread(os.path.join(ROOT, "README.md")), fread(SKILL)
        for name, text in (("README.md", readme), ("SKILL.md", skill)):
            self.assertIn("A `python3` line typed on Windows, with its file missing or with no file at all, can make "
                          "Python's install manager install a Python by itself (seen on Windows 11)", flat(text), name)
            self.assertEqual([], lines_with_neither_form(text), name)
            self.assertTrue(any(re.match(r"python3\s", c) for c in code_lines(text)), name)
        self.assertIn("in Git Bash, which Claude Code's Bash tool runs there, `cd ~; export PYTHON_MANAGER_AUTOMATIC_INSTALL=0; "
                      "python -I -V`", flat(skill))
        # its control: no system named, a neighbour item's or the next sentence's Linux, and a python line with no
        # variable, and a fenced python3 line are found; a sentence that names Linux, the words "in place of", a bare
        # name and a guarded line are not
        planted = ("Run `python3 -I a.py`. On Linux it ends.\n\n- for Linux;\n- what `python3 --version` prints;\n\n"
                   "| on Linux | x |\n| it goes | `python3 -I b.py` |\n\nUse `python -I c.py` there, or `python -I`.\n\n"
                   "On Linux, run `python3 -I d.py`. Use `py -3 -I` in place of `python3 -I`. There `python3` is a "
                   "stand-in. Run `$env:PYTHON_MANAGER_AUTOMATIC_INSTALL='0'; python -I e.py`.\n\n"
                   "On Linux:\n\n```\npython3 -I f.py\n```\n")
        self.assertEqual(["python3 -I a.py", "python3 --version", "python3 -I b.py", "python -I c.py", "python -I",
                          "python3 -I f.py"], lines_with_neither_form(planted))


    def test_G8_65_on_windows_every_py_line_the_pages_give_follows_cd_home(self):
        # Row R315: the Command Prompt looks for a program in the folder it is in before the PATH (Microsoft's page on
        # the path command), so a py line typed there in a folder somebody else wrote can start that folder's py.exe;
        # PowerShell looks only on the PATH (about_Command_Precedence). Every py, pyw, python and pythonw line the README
        # and the skill give starts with `cd ~` in the same step, and both say to type it in PowerShell and why.
        readme, skill = fread(os.path.join(ROOT, "README.md")), fread(SKILL)
        why = ("Type these lines in PowerShell, as given: each starts with `cd ~`, because the Command Prompt looks for "
               "`py` in the folder it is in before anywhere else, so in a folder somebody else wrote it could start "
               "their program in place of Python. These lines are for PowerShell. In Command Prompt, open PowerShell ")
        # the maintainer's reviewer's words, whole in the README; the skill never says "first" (its own word rule)
        ends = {"README.md": "first (type powershell and press Enter).",
                "SKILL.md": "before typing them (type powershell and press Enter)."}
        for name, text in (("README.md", readme), ("SKILL.md", skill)):
            self.assertEqual([], py_lines_away_from_home(text), name)
            self.assertIn(why + ends[name], flat(text), name)
            self.assertNotIn("set PYTHON_MANAGER_AUTOMATIC_INSTALL=0", text, name)
            self.assertTrue(any(c.startswith("cd ~; ") and " py " in f" {c} " for c in code_lines(text)), name)
        # its control: a py launch, a manager command, a python line and a fenced line with no cd first are found, and
        # so is a cd that comes after the launch or goes elsewhere; the bare names, a python3 line and a line that
        # starts with cd ~ are not
        planted = ("Run `py -3 -I a.py`, then `py install default`, or `$env:PYTHON_MANAGER_AUTOMATIC_INSTALL='0'; "
                   "python -I b.py`. Also `py -3 -I c.py; cd ~` and `cd C:\\x; py -3 -I d.py`. The names `py`, `python` "
                   "and `py -3 -I`; on Linux `python3 -I e.py`; and `cd ~; py install default`, "
                   "`cd ~; $env:PYTHON_MANAGER_AUTOMATIC_INSTALL='0'; py -3 -I f.py`.\n\n```\npyw g.pyw\n```\n")
        self.assertEqual(["py -3 -I a.py", "py install default",
                          "$env:PYTHON_MANAGER_AUTOMATIC_INSTALL='0'; python -I b.py", "py -3 -I c.py; cd ~",
                          "cd C:\\x; py -3 -I d.py", "pyw g.pyw"], py_lines_away_from_home(planted))

    def test_G8_75_python_off_the_path_is_said_as_both_ways_it_was_seen(self):
        # Row R330: after python.org's installer with its defaults, python and python3 reached the Microsoft Store's
        # stand-in at one Windows 11 desktop and were not recognized at another (2026-12-16). Both pages say each, as
        # seen and where; neither says one of them as what always happens. The next step after each is G8_88's (row R391).
        either = ("`python` and `python3` either reach the Microsoft Store's stand-in, which prints \"Python was not "
                  "found\" and runs nothing (seen at a Windows 11 desktop), or are not recognized at all (seen at another "
                  "Windows 11 desktop)")
        always = "and there `python` and `python3` reach the Microsoft Store's stand-in"
        for name, text in (("README.md", flat(fread(os.path.join(ROOT, "README.md")))), ("SKILL.md", flat(fread(SKILL)))):
            self.assertIn(either, text, name)
            self.assertNotIn(always, text, name)
        # its control: the sentence as 0.1.5 gave it says one way only, and is found by the same reads
        old = ("puts `py` on the path and leaves `python` off it, " + always + ", which prints \"Python was not found\" "
               "and runs nothing (seen at a Windows 11 desktop).")
        self.assertIn(always, old)
        self.assertNotIn(either, old)

    def test_G8_88_on_windows_python_is_asked_then_py_and_only_then_comes_an_install(self):
        # Row R391: the pages led with py, and on Windows computers of three kinds (11 Pro, 11 Home, 10 Home) py was
        # missing while python was there. So: python is asked for its version, then py, in PowerShell
        # and (the skill) in Git Bash; the tool's line in a step is the name that step asked; and the install comes
        # after both, once.
        ps, bash = "cd ~; $env:PYTHON_MANAGER_AUTOMATIC_INSTALL='0'; ", "cd ~; export PYTHON_MANAGER_AUTOMATIC_INSTALL=0; "
        readme, skill = flat(fread(os.path.join(ROOT, "README.md"))), flat(fread(SKILL))
        tool = " windstorm-repo-minions\\scripts\\minions.py look OWNER/NAME"
        orders = {"README.md": (readme, [ps + "python -I -V", ps + "python -I" + tool, ps + "py -3 -I -V", ps + "py -3 -I" + tool]),
                  "SKILL.md": (skill, [ps + "python -I -V", bash + "python -I -V", ps + "python -I", bash + "python -I",
                                       ps + "py -3 -I -V", bash + "py -3 -I -V", ps + "py -3 -I", bash + "py -3 -I"])}
        install = "Only if neither of the two gives you such a Python, there is none here that this tool can use"
        for name, (text, order) in orders.items():
            self.assertEqual([], out_of_order(text, order, install), name)
        # its control: the order 0.1.6 gave, an install named before py was asked, and a step that is missing are found
        text, order = orders["README.md"]
        steps = [f"`{line}`" for line in order]
        self.assertEqual([], out_of_order(" ".join(steps) + install, order, install))
        for bad in (" ".join(steps[2:] + steps[:2]) + install, " ".join(steps[:2]) + install + " ".join(steps[2:]),
                    " ".join(steps[:2] + steps[3:]) + install, " ".join(steps) + install + install):
            self.assertNotEqual([], out_of_order(bad, order, install), bad)
        # the tool's own help said that setup is for "(Linux)", when it ran on Windows already (seen 2026-12-23)
        out = subprocess.run([sys.executable, "-I", "-B", os.path.join(ROOT, "scripts", "minions.py"), "-h"], capture_output=True, text=True,
                             timeout=60, stdin=subprocess.DEVNULL, encoding="utf-8", env=dict(os.environ, PYTHONIOENCODING="utf-8")).stdout
        self.assertIn("install one runner for one private repository on this computer (Linux or Windows)", flat(out))

    def test_G8_94_the_version_has_a_command_and_both_pages_name_it(self):
        # Row R404: the skill promised "that message or the version" and no command; --version ended as typed wrong. It is
        # typed here as a person does, on the system the tests run on, in an empty home folder that stays empty.
        script = os.path.join(ROOT, "scripts", "minions.py")
        version = re.search(r'^VERSION = "([0-9.]+)"', fread(script), re.M).group(1)
        with tempfile.TemporaryDirectory() as home:
            got = subprocess.run([sys.executable, "-I", script, "--version"], capture_output=True, stdin=subprocess.DEVNULL,
                                 env=dict(os.environ, HOME=home, USERPROFILE=home), timeout=60)
            self.assertEqual(os.listdir(home), [])
        self.assertEqual((got.returncode, got.stdout.decode().splitlines(), got.stderr), (0, ["Windstorm Repo Minions " + version], b""))
        self.assertIn("`--version` in place of `look OWNER/NAME` prints the version", flat(fread(os.path.join(ROOT, "README.md"))))
        self.assertIn("`--version` after the script prints the version", flat(fread(SKILL)))

    def test_G8_69_the_pages_give_powershells_own_words_for_git_not_found(self):
        # Row R323: the pages quoted Claude Code's words for a Git it does not find. A person or an agent that types a
        # git line reads PowerShell's own, and SKILL.md gave the step for Debian alone.
        words = ("\"The term 'git' is not recognized as the name of a cmdlet, function, script file, or operable program\" "
                 "(PowerShell 7 says it in almost the same words)")
        path = "`$env:Path += ';C:\\Program Files\\Git\\cmd'`"
        for name, text in (("README.md", flat(fread(os.path.join(ROOT, "README.md")))), ("SKILL.md", flat(fread(SKILL)))):
            self.assertEqual(text.count(words), 1, name)
            near = text[text.index(words) - 1300:text.index(words) + 700]  # beside them: both steps, the person's and the line
            for step in (path, "the line again in the same window", "installing Git for Windows from git-scm.com", "a new terminal"):
                self.assertIn(step, near, name)
            # Seen 2026-12-24 on Windows 10 and 11 without Git: the step has to stand before the line it is needed for,
            # and no line for Windows joins two with &&, which Windows PowerShell 5.1 refuses.
            line = text.index("`git clone --branch")
            self.assertIn("Git for Windows from https://git-scm.com", text[max(0, line - 400):line], name)
            self.assertNotIn("&& git clone", text, name)

    def test_G8_42_the_readme_says_what_to_do_where_claude_is_not_found_on_windows(self):
        # Row R290: on Windows 11 Claude Code's native installer (2.1.346, seen three times by others of this family)
        # said its folder is not in the PATH and did not add it, so a line that starts with claude is not found there
        # until the person adds it. The README says so where its first such line stands; every other one points there.
        readme, skill = fread(os.path.join(ROOT, "README.md")), fread(SKILL)
        said = ("On Windows, Claude Code's native installer can leave `claude` off the path: it says that its folder, "
                "`.local\\bin` in the person's own folder, is not in the PATH and does not add it (seen on Windows 11 with "
                "Claude Code 2.1.346). Where a line that starts with `claude` is not found there, adding that folder to "
                "their PATH, by the steps the installer prints, and opening a new terminal is the person's own step.")
        there = "on Windows, where `claude` is not found, step 1 above says what to do"
        first = [b for b in blocks(readme) if said in flat(b)]
        self.assertTrue(len(first) == 1 and first[0].lstrip().startswith("1. Clone this repository"),
                        "step 1 of the README's Install does not say it")
        self.assertEqual(claude_lines_alone(readme, said, there), [])
        self.assertEqual(claude_lines_alone(skill, said, there), [])
        self.assertGreater(len([c for c in code_lines(readme) if c.startswith("claude ")]), 1)  # the reader finds them
        # its control: a line with neither form is found, in a neighbour item too, inline and fenced; the two forms and
        # the bare name are not
        planted = (f"- Run `claude plugin list`. {said}\n- Run `claude --version`.\n- `claude --help` ({there})\n\n"
                   "The name `claude` alone.\n\n```\nclaude plugin install x\n```\n")
        self.assertEqual(claude_lines_alone(planted, said, there), ["claude --version", "claude plugin install x"])

    def test_G10_3_the_words_minions_update_lead_to_the_two_commands(self):
        # Row R293: the line at the start of a session says "minions update"; the skill must know those words.
        readme, skill = fread(os.path.join(ROOT, "README.md")), fread(SKILL)
        (there,) = [b for b in blocks(readme) if b.lstrip().startswith("**A newer version.**")]
        first, then = "claude plugin marketplace update CATALOG", "claude plugin update windstorm-repo-minions@CATALOG"
        self.assertLess(flat(there).index(f"`{first}`"), flat(there).index(f"`{then}`"))
        self.assertIn("goes on with the copy that `setup` put there, until you run `setup` again", flat(there))
        self.assertIn("and so does each runner with its two job hooks: run it once for each repository", flat(there))  # R307
        # the first of the two stops on git where it is not found by name: seen in a later PowerShell on Windows 11 (R280)
        self.assertIn("step 1 above says what to do, and what to do where the first one stops on Git", flat(there))
        (row,) = [b for b in blocks(skill) if b.startswith('| "minions update"')]
        self.assertIn('`../../README.md`, under "A newer version"', row)
        self.assertIn("with the person's yes", row)
        self.assertTrue(os.path.isfile(os.path.join(os.path.dirname(SKILL), "..", "..", "README.md")))

    def test_G8_43_the_readme_says_that_status_reads_the_watch_s_timer(self):
        # Row R296: the README of v0.1.4 still said that status reads the watch from its heartbeat and not from its timer,
        # so that a stopped timer goes unsaid for 15 minutes. The code has read the timer since v0.1.1 (rows R152, R153).
        readme = fread(os.path.join(ROOT, "README.md"))
        limits = readme.split("**Known limits.**", 1)[1].split("\n## ", 1)[0]
        said = ("Status reads the watch's timer at the moment you run it, and gives the time of the watch's last heartbeat "
                "beside it. A timer that is stopped or switched off is said then, with the way back")
        left = ("Before you run `status`, the line at the start of a Claude Code session tells you of it (the next point), "
                "and so does a job refused on GitHub.")  # row R291 changed this half
        self.assertEqual(len([b for b in blocks(limits) if said in flat(b) and left in flat(b)]), 1)
        self.assertEqual(timer_unread_words(readme), [])
        # its control: the words of v0.1.4, each found
        old = ("- Status's line is read from the watch's last heartbeat, not\n  from its timer at that moment. If the timer is "
               "stopped, status keeps saying it for up to\n  15 minutes of waking time. The hold's line is not read from the timer.")
        self.assertEqual(len(timer_unread_words(old)), 3)

    def test_a_known_fault_leaves_the_readme_with_the_version_that_cures_it(self):
        # The maintainer's ask 2026-12-22 (rows R374, R377, R378): a page that names a cured fault is false too. Its Known
        # points say "until", "due" or "in" a version: none may name this version or an earlier one. The CHANGELOG is a
        # record of what each version said, and is not read here.
        def late(page, version):
            """The points under "Known limits" that promise something for a version that is out with this one."""
            num = lambda v: tuple(int(x) for x in v.split("."))
            limits = page.split("**Known limits.**", 1)[1].split("\n## ", 1)[0]
            return [flat(b)[:90] for b in blocks(limits)
                    for v in re.findall(r"\b(?:until|due|planned for|cured in|in) (\d+\.\d+\.\d+)\b", flat(b), re.I)
                    if num(v) <= num(version) and re.search(r"\(row R\d+", flat(b))]
        readme = fread(os.path.join(ROOT, "README.md"))
        version = re.search(r'^VERSION = "([0-9.]+)"', fread(os.path.join(ROOT, "scripts", "minions.py")), re.M).group(1)
        self.assertEqual(late(readme, version), [])
        # its control: points as the pages wrote them, found at the version they name and after it, and not before
        planted = ("**Known limits.**\n\n- One (row R374, issue #623). This is so in every version since 0.1.0; due 0.1.8.\n"
                   "- Two. Until 0.1.8, planned for\n  2026-12-31: wait (row R377).\n- Three. Windows is due in 0.2.0 (row R288).\n")
        self.assertEqual([len(late(planted, v)) for v in ("0.1.7", "0.1.8", "0.1.10", "0.2.0")], [0, 2, 2, 3])

    def test_G9_8_b_the_pages_name_no_version_as_to_come_that_is_this_one_or_before_it(self):
        # A limit cured in this version leaves the README with it: "Until 0.1.7" in 0.1.7's own README would be untrue.
        tool = fread(os.path.join(ROOT, "scripts", "minions.py"))
        here = re.search(r'(?m)^VERSION = "(\d+\.\d+\.\d+)"$', tool).group(1)
        for name, page in (("README.md", fread(os.path.join(ROOT, "README.md"))), ("SKILL.md", text())):
            self.assertEqual(said_to_come(page, here), [], name)
        # its control: each form is found, one broken over two lines too, and a later version's is not
        planted = ("- A. Until 0.1.7, planned for 2026-12-26, do it by hand.\n- B. Until\n  0.1.7 (row R1).\n- C. Due 0.1.6 (row R2).\n"
                   "- D. Cured in 0.1.7. Due 0.1.8. Windows is planned for 0.2.0.\n")
        self.assertEqual(said_to_come(planted, "0.1.7"), ["Until 0.1.7", "Until 0.1.7", "Due 0.1.6", "Cured in 0.1.7"])

    def test_G8_81_the_pages_name_every_place_in_the_home_that_the_tool_keeps_something(self):
        # Row R364, read in the code 2026-12-22: both pages said "uses only these" and left out the note that the line at
        # a session's start keeps in the folder Claude Code gives the plugin (new in 0.1.6). And no page, nor the tool,
        # says that the person's record holds nothing secret (row R362).
        readme, skill = flat(fread(os.path.join(ROOT, "README.md"))), flat(text())
        tool = fread(os.path.join(ROOT, "scripts", "minions.py"))
        self.assertIn('environ().get("CLAUDE_PLUGIN_DATA")', tool)  # the note's place, as the tool has it
        for name, page, start in (("README.md", readme, "In your own home folder it uses only these:"),
                                  ("SKILL.md", skill, "In the person's home folder this skill uses only these:")):
            self.assertEqual(page.count(start), 1, name)
            said = page.split(start)[1].split("Installing the plugin is Claude Code's own act")[0]
            for place in ("~/windstorm-repo-minions", "~/.config/gh", "~/.minions", "~/repo-minions-record",
                          "the folder Claude Code gives the plugin for its data"):
                self.assertIn(place, said, name)
            self.assertNotIn("nothing secret", page.lower(), name)
        self.assertNotIn("Nothing secret is in here", tool)
        self.assertIn("a runner's settings file (`.env`) that was kept for you there holds your own lines, and such a "
                      "line can be a key or a password", readme)

    def test_G8_82_the_install_steps_say_that_updates_are_off_until_the_person_switches_them_on(self):
        # Row R365: Claude Code leaves auto-update off for a catalog a person adds (its page "Discover plugins", read
        # 2026-12-22), so the install steps themselves say it, with the one step, and never when an update comes.
        readme = flat(fread(os.path.join(ROOT, "README.md")))
        steps = readme.split("If you are the agent that was sent here:")[1].split("If you are an agent setting this up")[0]
        self.assertIn("Claude Code does not update this plugin by itself until you switch that on. The step is theirs: type "
                      "`/plugin`, open the Marketplaces tab, choose the catalog this plugin came from, and choose \"Turn "
                      "on auto-update\". It counts for every plugin of that catalog. A clone is never updated by "
                      "itself.", steps)
        self.assertNotIn("within the hour", readme)

    def test_G8_64_no_line_the_pages_give_joins_two_commands_with_and_and(self):
        # R314, seen 2026-12-14 from a test lane's report: the clone was "cd ~ && git clone ...", and the README says to
        # run it in PowerShell on Windows, where Windows PowerShell 5.1 (a stock Windows has no other) refuses "&&".
        # A line that is for Debian and Ubuntu alone ("sudo apt ...") may keep it; every other line is typed as two.
        pages = {"README.md": fread(os.path.join(ROOT, "README.md")), "SKILL.md": text()}
        for name, page in pages.items():
            spans = re.findall(r"`([^`\n]+)`", page) + re.findall(r"```[^\n]*\n(.*?)```", page, re.S)
            joined = [s for s in spans if "&&" in s and not s.startswith("sudo apt ")]
            self.assertEqual(joined, [], f"{name}: a line given to a person joins commands with &&")
            self.assertIn("`cd ~`", page, name)
        # what it reads, each fault planted: the old clone line, one in a block, and the Debian line kept
        planted = "`cd ~ && git clone x`\n```\ncd ~ && ls\n```\n`sudo apt update && sudo apt install git`\n"
        spans = re.findall(r"`([^`\n]+)`", planted) + re.findall(r"```[^\n]*\n(.*?)```", planted, re.S)
        self.assertEqual([s for s in spans if "&&" in s and not s.startswith("sudo apt ")], ["cd ~ && git clone x",
                                                                                          "cd ~ && ls\n"])


def blocks(t: str) -> list:
    """A markdown text's paragraphs, list items and table rows, each read alone, its fenced blocks taken out."""
    return re.split(r"\n\s*\n|\n(?=\s*(?:[-*|]|\d+\.)\s)", re.sub(r"(?ms)^```[^\n]*\n.*?^```[ \t]*$", "", t))


def timer_unread_words(t: str) -> list:
    """Row R296: each place that says the watch's timer is not read, or that its stop goes unsaid for a while."""
    return re.findall(r"not from its timer|not read from the timer|keeps saying it for up to", flat(t))


def said_to_come(page: str, here: str) -> list:
    """Every place a page names a version as still to come that is `here` or before it."""
    of = lambda v: tuple(int(x) for x in v.split("."))
    return [m.group(0) for m in re.finditer(r"(?i)\b(?:until|due(?: in)?|cured in|planned for|comes (?:in|with)) v?(\d+\.\d+\.\d+)\b", flat(page))
            if of(m.group(1)) <= of(here)]


def claude_lines_alone(t: str, said: str, there: str) -> list:
    """Row R290: each code line that runs claude by name in a block that holds neither `said` nor `there`."""
    out = [c for b in blocks(t) if said not in flat(b) and there not in flat(b)
           for c in re.findall(r"`([^`]+)`", flat(b)) if c.startswith("claude ")]
    fenced = [line.strip() for m in re.findall(r"(?ms)^```[^\n]*\n(.*?)^```[ \t]*$", t) for line in m.splitlines()]
    return out + [line for line in fenced if line.startswith("claude ")]


def out_of_order(text: str, order: list, last: str) -> list:
    """Row R391: what keeps `text` from giving each code line of `order`, one after the other, and then `last`, once."""
    at, found = 0, []
    for line in order:
        i = text.find(f"`{line}`")
        if i < 0 or i < at:
            found.append(line)
        else:
            at = i
    if text.count(last) != 1 or text.index(last) < at:
        found.append(last)
    return found


def lines_with_neither_form(t: str) -> list:
    """Rows R280 and R281, the one reader of both tests: each python3 line whose own sentence does not name Linux, and
    each python, pythonw, py and pyw launch with no PYTHON_MANAGER_AUTOMATIC_INSTALL=0 before it, inline or fenced. A
    list item and a table row are read alone, so none borrows a word; a fenced line has no sentence to say it. Left
    out: a manager command (py install, list, uninstall, help) and the bare names `python`, `py` and `py -3 -I`."""
    fence = re.compile(r"^```[^\n]*\n(.*?)^```[ \t]*$", re.M | re.S)
    found = []
    for block in re.split(r"\n\s*\n|\n(?=\s*(?:[-*|]|\d+\.)\s)", fence.sub("", t)):
        for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z`])", flat(block)):
            for m in re.finditer(r"`([^`]+)`", sentence):
                named = "Linux" in sentence or sentence[:m.start()].endswith("in place of ")
                found.append((m.group(1).strip(), named))
    found += [(line.strip(), False) for block in fence.findall(t) for line in block.splitlines()]
    return [line for line, named in found if launches_unguarded(line, named)]


def launches_unguarded(line: str, named: bool) -> bool:
    if line in ("python", "py", "py -3 -I"):
        return False
    for seg in re.split(r"\s*(?:;|&&|\|\|)\s*", line):
        if re.search(r"PYTHON_MANAGER_AUTOMATIC_INSTALL\s*=\s*['\"]?0['\"]?", seg):
            return False  # everything after it on the line runs with the variable set
        words = seg.split()
        word = re.sub(r"(?i)\.exe$", "", re.split(r"[\\/]", words[0])[-1]).lower() if words else ""
        if word == "python3" and len(words) > 1 and not named:
            return True
        if word in ("python", "pythonw"):
            return True
        if word in ("py", "pyw") and not (len(words) > 1 and words[1] in ("install", "list", "uninstall", "help")):
            return True
    return False


def py_lines_away_from_home(t: str) -> list:
    """Row R315: each code line, inline or fenced, that starts py, pyw, python or pythonw (a manager command too) in any
    of its parts and whose first part is not `cd ~`. Left out: the bare names `py`, `python` and `py -3 -I`."""
    found = []
    for line in (c.strip() for c in code_lines(t)):
        if line in ("python", "py", "py -3 -I"):
            continue
        parts = [p for p in re.split(r"\s*(?:;|&&|\|\|)\s*", line) if p]
        firsts = [re.sub(r"(?i)\.exe$", "", re.split(r"[\\/]", p.split()[0])[-1]).lower() for p in parts]
        if any(w in ("py", "pyw", "python", "pythonw") for w in firsts) and parts[0] != "cd ~":
            found.append(line)
    return found


def code_lines(t: str) -> list:
    """Every code line of a markdown text: each inline span (outside fenced blocks), then each fenced block's lines."""
    fence = re.compile(r"^```[^\n]*\n(.*?)^```[ \t]*$", re.M | re.S)
    spans = re.findall(r"`([^`\n]+)`", fence.sub("", t))
    return spans + [line for block in fence.findall(t) for line in block.splitlines()]


# R243: the words that say a single account is the only one who can read or change a file
ONE_READER = re.compile(
    r"\b(?:readable|writable|changeable|read|written|changed)\s+(?:only\s+)?by\s+(?:you|your account|its owner|the owner|"
    r"the person|the runner user|the runner|that user)(?:\s+only|\s+alone)\b"
    r"|\b(?:readable|writable)\s+only\s+by\b"
    r"|\bonly\s+(?:you|your account|the person|its owner|the runner user)\s+(?:can|may)\s+(?:read|see|open|write|change)"
    r"|\bprivate\s+to\s+(?:you|the person)\b|\b(?:nobody|no one)\s+else\s+(?:can|may)\b", re.I)


def printed_strings(source: str) -> list:
    """Every string the script holds as a value (plain and f-string parts; docstrings and comments are not printed)."""
    import ast
    tree = ast.parse(source)
    docs = {id(n.body[0].value) for n in ast.walk(tree) if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef,
            ast.ClassDef)) and n.body and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
    return [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs]


def tearDownModule():
    machine_guard.check()  # rule 17 (R142): a test that reached this machine fails the run


if __name__ == "__main__":
    unittest.main()
