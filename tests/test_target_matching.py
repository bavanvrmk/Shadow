"""Target recovery with simulated actions. No network or desktop required."""
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from core.agent.matching import ranked, TargetChoices
from core.agent.registry import Result
from core.agent.service import Service
from core.agent.windows_input import near_controls


class RankingTests(TestCase):
    def test_typo_accent_and_title_suffix(self):
        self.assertEqual(ranked("Spootify",["Notepad","Spotify Premium"]),["Spotify Premium"])
        self.assertEqual(ranked("resume",["Résumé"]),["Résumé"])
        self.assertEqual(ranked("report final",["Final - Report"]),["Final - Report"])

    def test_wrong_number_extension_or_intent(self):
        self.assertFalse(ranked("Report 2026.pdf",["Report 2025.pdf","Report 2026.exe"]))
        self.assertFalse(ranked("Install",["Uninstall"]))
        self.assertFalse(ranked("Send",["Do not send"]))
        self.assertFalse(ranked("X",["Exit"]))

    def test_ambiguous_names(self):
        self.assertFalse(ranked("Alex",["Alex Chen","Alex Chan"],strict=True))
        self.assertFalse(ranked("Alex",["Alex","Alex"],strict=True))
        self.assertEqual(ranked("Pranva CCEB",["Pranav CCEB","Arun"],strict=True),["Pranav CCEB"])

    def test_roles_and_groups_are_preserved(self):
        button = Mock(IsEnabled=True)
        button.GetParentControl.return_value.ControlTypeName="GroupControl"
        button.GetParentControl.return_value.Name="Player controls"
        with patch("core.agent.windows_input.controls",return_value=[(button,"Button","Previous")]):
            self.assertEqual(near_controls(None,None,"previuos","move"),["Button: Player controls > Previous"])
            self.assertFalse(near_controls(None,None,"MenuItem: previuos","move"))
            self.assertFalse(near_controls(None,None,"Playlist > previuos","move"))


class RecoveryTests(TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.model=Mock()
        self.review=Mock(return_value=dict(status="satisfied",evidence="correct"))
        self.service=Service(root.name,desktop_model=self.model,visual_verifier=self.review)
        self.service.start=Mock()
        self.service.engine.notify=Mock()
        self.action=Mock()
        self.service.registry.get("input").handler=self.action
        self.focused=Result("Focused",data={"screen":{"app":"Example","handle":1,"existing":True}},evidence=[{"visible":True}])
        self.plan='{"steps":[{"op":"open","target":"Exampel"},{"op":"move","target":"Previuos"}]}'
        self.choice='{"steps":[{"op":"match","target":"1"}]}'

    def run_command(self):
        task=self.service.command_task("Focus Exampel and hover on Previuos")
        return self.service.engine.run(task["id"])

    def test_corrects_both_targets_without_replaying_focus(self):
        self.model.side_effect=[self.plan,self.choice,self.choice]
        self.action.side_effect=[TargetChoices("window",["Example"]),self.focused,
                                 TargetChoices("control",["Button: Previous"]),self.focused]
        state=self.run_command()
        self.assertEqual(state["status"],"completed")
        self.assertEqual([c.args[1]["op"] for c in self.action.call_args_list],["open","focus","move","move"])
        self.assertEqual(self.action.call_args.args[1]["target"],"Button: Previous")
        self.review.assert_called_once()

    def test_rejects_invented_candidate(self):
        self.model.side_effect=[self.plan,self.choice.replace('"1"','"9"'),self.choice.replace('"1"','"9"')]
        self.action.side_effect=TargetChoices("window",["Example"])
        self.assertEqual(self.run_command()["status"],"needs_input")
        self.action.assert_called_once()

    def test_exact_direct_move_needs_only_final_frame(self):
        self.model.return_value=self.plan
        self.action.return_value=self.focused
        self.assertEqual(self.run_command()["status"],"completed")
        self.model.assert_called_once()
        self.review.assert_called_once()
