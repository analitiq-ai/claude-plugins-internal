"""A spec kept outside the repo under review: the user binds a PR to a spec folder of another git repo at one commit
by typing `bind-spec owner/repo#N <folder>[@<commit>]`, and every round of that PR grades against a copy of it."""
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from paths import PLUGIN  # noqa: F401  (puts the plugin's scripts on the path)

import helpers  # noqa: F401
import test_gate
from test_gate import ASSESS, REVIEW
from test_worktree_facts import git

import externalspec
import ledger

FOLDER = "specs/12-login"
SPEC, CHANGED = "# Login\n\nb.py prints 20 lines.\n", "# Login\n\nb.py prints 21 lines.\n"


def spec_repo(at: Path, files: dict) -> str:
    """A git repo at `at` holding `files`, committed; its HEAD."""
    at.mkdir(parents=True, exist_ok=True)
    git(at, "init", "-q", "-b", "main")
    git(at, "config", "user.email", "t@example.com")
    git(at, "config", "user.name", "t")
    return commit(at, files)


def commit(at: Path, files: dict, message="docs: spec") -> str:
    for name, text in files.items():
        (at / name).parent.mkdir(parents=True, exist_ok=True)
        (at / name).write_text(text)
    git(at, "add", "-A")
    git(at, "commit", "-q", "-m", message)
    return git(at, "rev-parse", "HEAD")


class Resolve(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name).resolve() / "app.codeworks"
        self.first = spec_repo(self.repo, {f"{FOLDER}/spec.md": SPEC, f"{FOLDER}/plan.md": "# Plan\n"})
        self.second = commit(self.repo, {f"{FOLDER}/spec.md": CHANGED})

    def test_a_folder_names_the_spec_repo_the_folder_and_heads_commit_with_its_spec_md(self):
        for word, cwd in ((str(self.repo / FOLDER), "/"), (f"app.codeworks/{FOLDER}", self.tmp.name),
                          (f"../{FOLDER}", str(self.repo / "specs"))):
            with self.subTest(word=word):
                found = externalspec.resolve(word, cwd)
                self.assertEqual(found, {"repo": str(self.repo), "folder": FOLDER, "commit": self.second,
                                         "blob": git(self.repo, "rev-parse", f"{self.second}:{FOLDER}/spec.md")})

    def test_a_commit_after_the_at_sign_pins_that_commit(self):
        for rev in (self.first, self.first[:9], "HEAD~1", "main~1"):
            with self.subTest(rev=rev):
                found = externalspec.resolve(f"{self.repo / FOLDER}@{rev}", "/")
                self.assertEqual((found["commit"], found["blob"]),
                                 (self.first, git(self.repo, "rev-parse", f"{self.first}:{FOLDER}/spec.md")))

    def test_a_folder_holding_an_at_sign_needs_no_commit_and_a_commit_holding_one_is_read_whole(self):
        odd = Path(self.tmp.name).resolve() / "me@corp" / "app.codeworks"
        head = spec_repo(odd, {f"{FOLDER}/spec.md": SPEC})
        self.assertEqual(externalspec.resolve(str(odd / FOLDER), "/")["commit"], head)
        self.assertEqual(externalspec.resolve(f"{odd / FOLDER}@HEAD", "/")["commit"], head)
        self.assertEqual(externalspec.resolve(f"{self.repo / FOLDER}@HEAD@{{1}}", "/")["commit"], self.first)

    def test_what_names_no_spec_folder_at_a_commit_is_refused_saying_why(self):
        outside = Path(self.tmp.name) / "loose" / "specs" / "1-x"
        outside.mkdir(parents=True)
        commit(self.repo, {"specs/13-empty/spec.md": "", "specs/14-plan-only/plan.md": "# Plan\n",
                           "docs/15-x/spec.md": SPEC})
        cases = {str(outside): "no git repository", str(self.repo): "not a spec folder",
                 str(self.repo / "docs/15-x"): "specs", f"{self.repo / FOLDER}@nope": "`nope` is no commit",
                 f"{self.repo / FOLDER}@": "names no spec folder", "@HEAD": "names no spec folder",
                 str(self.repo / "specs/13-empty"): "missing or empty",
                 str(self.repo / "specs/14-plan-only"): "missing or empty",
                 f"{self.repo / FOLDER}@--output=/tmp/x": "is no commit"}
        for word, why in cases.items():
            with self.subTest(word=word):
                with self.assertRaises(ValueError) as raised:
                    externalspec.resolve(word, "/")
                self.assertIn(why, str(raised.exception))


class Copy(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        state = mock.patch.dict(os.environ, {"REVIEWER_STATE_DIR": str(Path(self.tmp.name) / "state")})
        state.start()
        self.addCleanup(state.stop)
        self.repo = Path(self.tmp.name).resolve() / "app.codeworks"
        spec_repo(self.repo, {f"{FOLDER}/spec.md": SPEC, f"{FOLDER}/contracts/api.md": "# API\n",
                              "specs/99-other/spec.md": "# Other\n"})
        (self.repo / FOLDER / "link.md").symlink_to("spec.md")
        commit(self.repo, {})
        self.binding = externalspec.resolve(str(self.repo / FOLDER), "/")

    def files(self, folder: Path) -> dict:
        return {p.relative_to(folder).as_posix(): p.read_text() for p in sorted(folder.rglob("*")) if p.is_file()}

    def test_the_copy_holds_the_folders_files_at_the_commit_and_no_link(self):
        copy = externalspec.ensure_copy(self.binding)
        self.assertEqual(copy, externalspec.copy_path(self.binding))
        self.assertEqual(self.files(copy), {"contracts/api.md": "# API\n", "spec.md": SPEC})
        self.assertFalse((copy / "link.md").exists())

    def test_a_later_edit_in_the_spec_repo_does_not_reach_the_copy(self):
        commit(self.repo, {f"{FOLDER}/spec.md": CHANGED})
        shutil.rmtree(externalspec.ensure_copy(self.binding))
        self.assertEqual((externalspec.ensure_copy(self.binding) / "spec.md").read_text(), SPEC)

    def test_a_copy_whose_spec_md_was_changed_is_made_again(self):
        copy = externalspec.ensure_copy(self.binding)
        (copy / "spec.md").write_text("# Login\n\nAnything goes.\n")
        self.assertEqual((externalspec.ensure_copy(self.binding) / "spec.md").read_text(), SPEC)

    def test_an_intact_copy_is_used_with_the_spec_repo_gone(self):
        externalspec.ensure_copy(self.binding)
        shutil.rmtree(self.repo)
        self.assertEqual((externalspec.ensure_copy(self.binding) / "spec.md").read_text(), SPEC)

    def test_a_missing_copy_with_the_spec_repo_gone_says_what_to_do(self):
        shutil.rmtree(self.repo)
        with self.assertRaises(RuntimeError) as raised:
            externalspec.ensure_copy(self.binding)
        for part in (FOLDER, str(self.repo), externalspec.USAGE):
            self.assertIn(part, str(raised.exception))
        self.assertEqual(list(externalspec.copy_path(self.binding).parent.iterdir()), [])


class BindSpec(test_gate.Gate):
    """The user's `bind-spec` and what every launch of the bound PR does with it."""

    def setUp(self):
        super().setUp()
        self.specs = Path(self.tmp.name).resolve() / "demo.codeworks"
        self.first = spec_repo(self.specs, {f"{FOLDER}/spec.md": SPEC})

    def say(self, prompt):
        return self.hook("UserPromptSubmit", prompt=prompt).get("hookSpecificOutput", {}).get("additionalContext", "")

    def bind(self, word=f"demo.codeworks/{FOLDER}", pr="acme/demo#7"):
        return self.say(f"bind-spec {pr} {word}")

    def binding(self):
        with mock.patch.dict(os.environ, {"REVIEWER_STATE_DIR": str(self.state_dir)}):
            return ledger.spec_binding("acme/demo", 7)

    def copy(self, binding=None):
        with mock.patch.dict(os.environ, {"REVIEWER_STATE_DIR": str(self.state_dir)}):
            return externalspec.copy_path(binding or self.binding())

    def without_spec(self):
        out = self.hook("PreToolUse", "Workflow", {"name": REVIEW, "args": {"worktree": str(self.root)}})
        return out, out.get("hookSpecificOutput", {}).get("updatedInput", {}).get("args")

    def graded(self, commit=None):
        binding = self.binding()
        return (f"\n\nThis change implements the spec in {self.copy(binding)}/spec.md, a copy of spec folder {FOLDER} "
                f"of {self.specs} at commit {(commit or binding['commit'])[:12]}, kept outside the repo under review. "
                "Read it. Every requirement the spec states that the change does not meet is a finding: quote the "
                "requirement in its title. What the spec excludes bounds what you may ask for.")

    def gh_calls(self):
        log = Path(self.env["GH_LOG"])
        return [line for line in (log.read_text().splitlines() if log.exists() else [])
                if line.startswith(("issue comment", "issue edit"))]

    # --- the command --------------------------------------------------------------------------------

    def test_binding_before_any_round_answers_the_user_and_grades_every_internal_reviewer_against_the_copy(self):
        said = self.bind()
        for part in (f"acme/demo#7 is bound to spec folder {FOLDER} in {self.specs} at commit {self.first[:12]}",
                     str(self.copy())):
            self.assertIn(part, said)
        self.assertEqual((self.copy() / "spec.md").read_text(), SPEC)
        for n, launch in enumerate((self.launch, self.without_spec)):
            with self.subTest(spec="null" if launch == self.launch else "absent"):
                out, args = launch()
                self.assertEqual(self.decision(out), "allow", self.reason(out))
                for reviewer in args["waves"][0]:
                    self.assertIn(self.graded(), reviewer["prompt"])
                self.assertEqual(args["spec_folder"], str(self.copy()))
                self.run_reviewers(args, [])
                self.commit("b.py", f"fixed {n}\n", "fix: b")
        state = self.saved()
        self.assertEqual(state["external_spec"], self.binding())
        self.assertNotIn("spec", state)

    def test_the_user_sees_the_answer_too(self):
        out = self.hook("UserPromptSubmit", prompt=f"bind-spec acme/demo#7 demo.codeworks/{FOLDER}")
        self.assertEqual(out["systemMessage"], out["hookSpecificOutput"]["additionalContext"])
        self.assertIn("is bound to spec folder", out["systemMessage"])

    def test_the_pr_is_named_in_any_case_and_the_prompt_may_go_on_after_the_folder(self):
        self.bind(pr="ACME/Demo#7")
        self.say(f"bind-spec acme/demo#8 demo.codeworks/{FOLDER} - the org repo cannot hold specs")
        self.assertEqual(self.binding()["folder"], FOLDER)
        with mock.patch.dict(os.environ, {"REVIEWER_STATE_DIR": str(self.state_dir)}):
            self.assertIn("the org repo cannot hold specs", ledger.spec_binding("acme/demo", 8)["by"])

    def test_the_assessor_brief_names_the_copy(self):
        self.bind()
        _, args = self.launch()
        first = args["waves"][0][0]
        self.run_reviewers(args, [{"id": f"{first['short']}-1", "title": "t", "file": "b.py", "line": 3,
                                   "severity": "HIGH", "detail": "d"}])
        out, assess = self.launch(ASSESS)
        self.assertEqual(self.decision(out), "allow", self.reason(out))
        self.assertEqual(assess["spec_folder"], str(self.copy()))
        self.assertEqual(test_gate.SpecArgument.brief(self, args["round_ref"])["spec_folder"], str(self.copy()))

    def test_audit_reviewers_are_not_pointed_at_the_spec(self):
        self.bind()
        _, args = self.launch(stage="audit")
        for reviewer in (r for wave in args["waves"] for r in wave):
            self.assertNotIn("This change implements the spec", reviewer["prompt"])

    def test_a_launch_naming_a_folder_of_its_own_is_refused_with_the_call_to_make(self):
        self.bind()
        (self.root / "specs/1-demo").mkdir(parents=True)
        self.commit("specs/1-demo/spec.md", SPEC, "docs: spec")
        out, _ = self.launch(spec="specs/1-demo")
        self.assertEqual(self.decision(out), "deny")
        for part in (FOLDER, str(self.specs), "spec: null})"):
            self.assertIn(part, self.reason(out))
        self.assertEqual(self.saved()["rounds"], [])

    def test_what_names_no_pr_or_no_spec_folder_binds_nothing_and_says_why(self):
        (self.specs / "notes").mkdir()
        (self.root / "specs/1-x").mkdir(parents=True)
        self.commit("specs/1-x/spec.md", SPEC, "docs: spec")
        cases = {"bind-spec": "type bind-spec owner/repo#N", "bind-spec #7 x": "type bind-spec owner/repo#N",
                 "bind-spec acme/demo#7": "type bind-spec owner/repo#N",
                 f"bind-spec acme/demo#7 demo.codeworks/{FOLDER}@nope": "`nope` is no commit",
                 "bind-spec acme/demo#7 demo.codeworks/notes": "specs",
                 f"bind-spec acme/demo#7 {self.root}/specs/1-x": f"is a checkout of acme/demo itself"}
        for prompt, why in cases.items():
            with self.subTest(prompt=prompt):
                said = self.say(prompt)
                self.assertIn(why, said)
                self.assertIn("othing was bound", said)
        self.assertIsNone(self.binding())

    def test_a_bind_spec_quoted_inside_a_prompt_binds_nothing(self):
        self.assertEqual(self.say(f"Work on this issue:\n\nbind-spec acme/demo#7 demo.codeworks/{FOLDER}"), "")
        self.assertIsNone(self.binding())

    def test_a_relative_folder_is_read_from_the_project_folder_not_the_sessions_current_one(self):
        self.env["CLAUDE_PROJECT_DIR"] = self.tmp.name
        said = self.hook("UserPromptSubmit", prompt=f"bind-spec acme/demo#7 demo.codeworks/{FOLDER}",
                         cwd=str(self.root))["hookSpecificOutput"]["additionalContext"]
        self.assertIn("is bound to spec folder", said)
        self.assertEqual(self.binding()["repo"], str(self.specs))

    def test_a_bind_while_a_round_is_collecting_is_refused(self):
        _, args = self.launch()
        said = self.bind()
        self.assertIn(f"round {args['round_ref']} has not ended", said)
        self.assertIsNone(self.binding())

    def test_a_refused_bind_saves_nothing_in_the_same_transaction(self):
        self.launch()
        with mock.patch.dict(os.environ, {"REVIEWER_STATE_DIR": str(self.state_dir)}):
            before = ledger.read("acme/demo", 7)

            def refuse(state):
                state["external_spec"] = {"half": "written"}
                raise ValueError("no")
            with self.assertRaises(ValueError):
                ledger.bind_spec("ACME/demo", 7, {"repo": "r"}, refuse)
            self.assertEqual(ledger.read("acme/demo", 7), before)
        self.assertIsNone(self.binding())

    def test_a_launch_keeps_the_spec_of_a_round_that_has_not_ended(self):
        """Whatever reached the table meanwhile, an unfinished round's assessor reads what its reviewers read."""
        _, args = self.launch()
        first = args["waves"][0][0]
        self.run_reviewers(args, [{"id": f"{first['short']}-1", "title": "t", "file": "b.py", "line": 3,
                                   "severity": "HIGH", "detail": "d"}])
        with mock.patch.dict(os.environ, {"REVIEWER_STATE_DIR": str(self.state_dir)}):
            binding = externalspec.resolve(str(self.specs / FOLDER), "/")
            ledger.bind_spec("acme/demo", 7, binding, lambda state: None)
        out, assess = self.launch(ASSESS)
        self.assertEqual(self.decision(out), "allow", self.reason(out))
        self.assertIsNone(assess["spec_folder"])
        self.assertNotIn("external_spec", self.saved())
        self.submit_assessment(self.assessment(args["round_ref"], [f"{first['short']}-1"]))
        self.commit("b.py", "fixed\n", "fix: b")
        _, args = self.launch()
        self.assertIn(self.graded(), args["waves"][0][0]["prompt"])

    def test_a_round_whose_copy_is_lost_for_good_can_be_bound_again_mid_round(self):
        self.bind()
        _, args = self.launch()
        first = args["waves"][0][0]
        self.run_reviewers(args, [{"id": f"{first['short']}-1", "title": "t", "file": "b.py", "line": 3,
                                   "severity": "HIGH", "detail": "d"}])
        shutil.rmtree(self.copy())
        shutil.rmtree(self.specs)
        blocked, _ = self.launch(ASSESS)
        self.assertIn("bind the PR again", self.reason(blocked))
        moved = Path(self.tmp.name).resolve() / "moved.codeworks"
        # Another text: the same text in a fresh repo can be the very same commit, whose copy the bind makes again.
        spec_repo(moved, {f"{FOLDER}/spec.md": CHANGED})
        said = self.bind(f"moved.codeworks/{FOLDER}")
        self.assertIn(f"The spec round {args['round_ref']} opened with can no longer be read", said)
        out, assess = self.launch(ASSESS)
        self.assertEqual(self.decision(out), "allow", self.reason(out))
        self.assertEqual(assess["spec_folder"], str(self.copy()))
        self.assertEqual(self.binding()["repo"], str(moved))

    def test_a_bind_while_a_round_has_not_ended_is_refused(self):
        _, args = self.launch()
        first = args["waves"][0][0]
        self.run_reviewers(args, [{"id": f"{first['short']}-1", "title": "t", "file": "b.py", "line": 3,
                                   "severity": "HIGH", "detail": "d"}])
        said = self.bind()
        self.assertIn(f"round {args['round_ref']} has not ended", said)
        self.assertIsNone(self.binding())
        self.submit_assessment(self.assessment(args["round_ref"], [f"{first['short']}-1"]))
        self.assertIn("is bound to spec folder", self.bind())

    # --- what a binding replaces and what moves it -------------------------------------------------

    def test_a_bind_replaces_a_launchs_binding_and_releases_the_hold_its_changed_spec_md_put_on(self):
        (self.root / "specs/1-demo").mkdir(parents=True)
        self.commit("specs/1-demo/spec.md", SPEC, "docs: spec")
        _, args = self.launch(spec="specs/1-demo")
        self.run_reviewers(args, [])
        self.commit("specs/1-demo/spec.md", CHANGED, "docs: change the spec")
        self.assertEqual(self.decision(self.launch(spec="specs/1-demo")[0]), "deny")
        self.assertIn("spec_held", self.saved())
        said = self.bind()
        self.assertNotIn("still held", said)
        state = self.saved()
        self.assertEqual([k for k in ("spec", "spec_blob", "spec_held") if k in state], [])
        self.assertEqual(self.edit(), {})
        out, args = self.launch()
        self.assertEqual(self.decision(out), "allow", self.reason(out))
        self.assertIn(self.graded(), args["waves"][0][0]["prompt"])

    def test_an_edit_in_the_spec_repo_changes_nothing_until_the_user_binds_the_new_commit(self):
        self.bind()
        later = commit(self.specs, {f"{FOLDER}/spec.md": CHANGED}, "docs: rescope")
        _, args = self.launch()
        self.assertIn(self.graded(self.first), args["waves"][0][0]["prompt"])
        self.run_reviewers(args, [])
        first_copy = self.copy()
        self.assertIn(f"at commit {later[:12]}", self.bind())
        self.commit("b.py", "fixed\n", "fix: b")
        _, args = self.launch()
        self.assertIn(self.graded(later), args["waves"][0][0]["prompt"])
        self.assertEqual((self.copy() / "spec.md").read_text(), CHANGED)
        self.assertEqual((first_copy / "spec.md").read_text(), SPEC)

    def test_the_reply_says_when_the_folder_on_disk_is_not_the_bound_commit(self):
        (self.specs / FOLDER / "spec.md").write_text(CHANGED)
        self.assertIn(f"{FOLDER} on disk differs from that commit; only the commit is bound.", self.bind())
        commit(self.specs, {}, "docs: rescope")
        self.assertNotIn("differs", self.bind())

    def test_a_pinned_older_commit_is_bound_as_named(self):
        commit(self.specs, {f"{FOLDER}/spec.md": CHANGED}, "docs: rescope")
        self.bind(f"demo.codeworks/{FOLDER}@{self.first[:10]}")
        self.assertEqual(self.binding()["commit"], self.first)
        _, args = self.launch()
        self.assertIn(self.graded(self.first), args["waves"][0][0]["prompt"])

    # --- the copy at launch ----------------------------------------------------------------------------

    def test_a_launch_makes_a_missing_copy_again_from_the_spec_repo(self):
        self.bind()
        shutil.rmtree(self.copy())
        out, _ = self.launch()
        self.assertEqual(self.decision(out), "allow", self.reason(out))
        self.assertEqual((self.copy() / "spec.md").read_text(), SPEC)

    def test_a_launch_whose_copy_cannot_be_made_is_refused_in_either_mode_and_opens_no_round(self):
        self.bind()
        shutil.rmtree(self.copy())
        shutil.rmtree(self.specs)
        for mode in ("enforce", "log"):
            with self.subTest(mode=mode):
                out = self.hook("PreToolUse", "Workflow", {"name": REVIEW, "args": {"worktree": str(self.root)}},
                                mode=mode)
                self.assertEqual(self.decision(out), "deny")
                for part in (FOLDER, str(self.specs), "bind-spec owner/repo#N"):
                    self.assertIn(part, self.reason(out))
        self.assertEqual(self.saved()["rounds"], [])

    # --- a RESHAPE_SPEC ruling -------------------------------------------------------------------------

    def test_a_reshape_spec_ruling_tells_no_issue_and_its_unlock_says_where_to_reshape_and_how_to_bind(self):
        self.bind()
        _, args = self.launch()
        first = args["waves"][0][0]
        finding = f"{first['short']}-1"
        self.run_reviewers(args, [{"id": finding, "title": "t", "file": "b.py", "line": 3, "severity": "HIGH",
                                   "detail": "d"}])
        body = self.assessment(args["round_ref"], [finding], "RESHAPE_SPEC")
        body.update(user_decision="which root is canonical?", rationale="two rounds chose different roots")
        body["findings"][0].update(kind="spec_gap", mechanism="the canonical root is chosen round by round",
                                   spec_ref="FR-3")
        self.submit_assessment(body)
        self.assertEqual(self.gh_calls(), [])
        self.assertIn("still held; the user releases it with `unlock acme/demo#7`", self.bind())
        said = self.say("unlock #7")
        for part in ("which root is canonical?", "the canonical root is chosen round by round (FR-3)",
                     f"Spec folder: {FOLDER} in {self.specs} at commit {self.first[:12]}",
                     f"bind-spec acme/demo#7 {self.specs}/{FOLDER}@<commit>"):
            with self.subTest(part=part):
                self.assertIn(part, said)
        self.assertNotIn("This PR has no spec", said)


if __name__ == "__main__":
    unittest.main()
