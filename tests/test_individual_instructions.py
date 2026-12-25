import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import ImageDraw

from coach_skip import Decision
from coach_tools import individual_instructions as ins
from coach_tools import pc_defense, session
from coach_tools.navigation import Screen
from match_timing import action_gaps, defense_times
from modes import peak
from run_state import RunState
from test_ladder_run import menu


def hud():
    screen = menu(("0:29", 298, 82))
    ImageDraw.Draw(screen.image).rectangle((256, 67, 330, 94), fill=(245, 214, 8))
    return screen


def overview(man=False, tight=False):
    rows = [("个别指示", 160, 60), ("防守1", 200, 230), ("防守2", 720, 230), ("返回", 100, 615)]
    if man:
        rows += [("盯人", 210, 260), ("中卫戊", 210, 280), ("前锋丁", 210, 310)]
    if tight:
        rows += [("紧逼防守", 720, 260), ("前锋丙", 720, 295)]
    return menu(*rows)


def picker(side, *labels):
    return menu((f"请选择{side}球员", 420, 115), *[(s, 260, 200 + i * 65) for i, s in enumerate(labels)])


class InstructionsTests(unittest.TestCase):
    def test_action_timing_never_bridges_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"events.jsonl"
            path.write_text('{"event":"click","page":"a","time":"2026-01-01T00:00:00+00:00"}\n'
                            '{"event":"key","page":"b","time":"2026-01-01T00:00:01.500+00:00"}\n')
            self.assertEqual(action_gaps([path, path]), {"a": [1.5, 1.5]})

    def test_pause_footer_and_assignment_variants(self):
        footer = ("球队降容", 659, 616)
        self.assertIsNone(ins.pause_lineup(menu(footer)))
        self.assertEqual(ins.pause_lineup(menu(footer, ("比赛回放", 150, 164))), (659, 616))
        frame = menu(("完成", 1002, 75), ("个别指示", 64, 141), ("盯人", 257, 143),
                     ("无", 75, 188), ("終逼肪守", 89, 223), ("町人", 78, 258))
        self.assertEqual(pc_defense.sidebar(frame), "types")

    def test_early_stale_sidebar_is_not_clicked_twice(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(ins.time, "sleep") as sleep:
            match = Path(tmp)
            game = Mock(image=match/"game.jpg", pinned=(10, 20, {}))
            game.image.touch()
            log = RunState(match/"individual-instructions", mode="individual-instructions")
            log.save("lineup", kickoff_evidence="kickoff.jpg")
            game.capture.side_effect = [menu(), menu(), menu(), RuntimeError("stop test")]
            with patch.object(pc_defense, "sidebar", side_effect=["lineup", "lineup", "tactics"]):
                with self.assertRaisesRegex(RuntimeError, "stop test"):
                    ins.prepare(game, match, match/"STOP_TAPS")
            self.assertEqual([c.args[0] for c in game.action.call_args_list], [(119, 251), (117, 328)])
            self.assertEqual([c.args[0] for c in sleep.call_args_list][:2], [.35, .45])

    def test_assignment_menu_without_last_row(self):
        common = [("完成", 1002, 75), ("个别指示", 64, 141), ("盯人", 257, 143)]
        screen = menu(*common, ("无", 75, 188), ("繁逼肪守", 89, 223), ("町人", 78, 258))
        self.assertEqual(pc_defense.sidebar(screen), "types")
        self.assertEqual(pc_defense.sidebar(menu(*common, ("无", 75, 188))), "players")

    def test_pause_on_newly_visible_controls_but_throttle_a_repeated_request(self):
        bare = hud()
        controls = hud()
        controls.words.extend(menu(("可申请暂停", 996, 72), ("请求暂停", 1045, 215)).words)
        waiting = Screen(controls.image, controls.words + menu(("等待暂停", 700, 180)).words)
        with tempfile.TemporaryDirectory() as tmp, patch.object(ins.time, "time", return_value=100) as clock:
            d = Path(tmp)
            state = RunState(d/"new", mode="individual-instructions")
            self.assertEqual(ins.coach_pause_action(bare, state)[0], "request-pause-B")
            clock.return_value = 101
            self.assertIsNone(ins.coach_pause_action(bare, state))
            self.assertIsNone(ins.coach_pause_action(waiting, state))
            self.assertEqual(ins.coach_pause_action(controls, state)[0], "request-pause-from-coach-controls")
            clock.return_value = 102
            self.assertIsNone(ins.coach_pause_action(controls, state))
            reopened = RunState(d/"new", mode="individual-instructions")
            self.assertIsNone(ins.coach_pause_action(controls, reopened))
            legacy = RunState(d/"old", mode="individual-instructions")
            legacy.save("pause-requested", last_pause_at=100, pause_requests=1)
            self.assertIsNone(ins.coach_pause_action(controls, legacy))
            clock.return_value = 109
            self.assertEqual(ins.coach_pause_action(controls, legacy)[0], "request-pause-from-coach-controls")

    def test_cup_pause_guide_lists_the_b_key_for_both_attack_and_defense(self):
        screen = hud()
        screen.words.extend(menu(("可申请[暂停]", 968, 74), ("请求暂停", 913, 276)).words)
        with tempfile.TemporaryDirectory() as tmp:
            log = RunState(Path(tmp) / "cup", mode="individual-instructions")
            log.save("pause-requested", pause_requests=1, awaiting_coach_controls=True)
            self.assertIsNone(ins.coach_pause_action(screen, log))
            screen.words.extend(menu(("请求暂停", 1022, 276)).words)
            self.assertEqual(ins.coach_pause_action(screen, log)[0], "request-pause-from-coach-controls")
            self.assertIsNone(ins.coach_pause_action(screen, log))
            log.save("pause-requested", last_pause_at=0)
            self.assertEqual(ins.coach_pause_action(screen, log)[0], "request-pause-B")
            log.save("pause-requested", last_pause_at=0, pause_requests=5)
            self.assertIsNone(ins.coach_pause_action(screen, log))

    def test_timing_uses_the_saved_overview_even_with_legacy_event_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            match = Path(tmp)
            tactics = match / "individual-instructions"
            tactics.mkdir()
            stamps = ["2000-12-07T07:00:00+08:00", "2000-12-07T07:00:31+08:00", "2000-12-07T07:00:38+08:00"]
            events = [{"image": "kickoff.jpg", "page": "after-kickoff", "event": "verified", "time": stamps[0]},
                      {"image": "overview.jpg", "page": "verify-both-defensive-slots-after", "event": "observed",
                       "time": stamps[1]}]
            (tactics / "events.jsonl").write_text("\n".join(json.dumps(e) for e in events))
            (tactics / "progress.json").write_text(json.dumps({
                "phase": "complete", "verified": [ins.MAN, ins.TIGHT], "updated_at": stamps[2],
                "kickoff_evidence": "kickoff.jpg", "overview_evidence": "overview.jpg",
                "detail_evidence": {ins.MAN: "man.jpg", ins.TIGHT: "tight.jpg"}}))
            for image in ("kickoff.jpg", "overview.jpg", "man.jpg"):
                (tactics / image).touch()
            self.assertIsNone(defense_times(match))
            (tactics / "tight.jpg").touch()
            self.assertEqual(defense_times(match), (31, 7))
            saved = tactics / "progress.json"
            record = json.loads(saved.read_text())
            record["resume_evidence"] = "pitch.jpg"
            record["updated_at"] = "2000-12-07T08:00:00+08:00"
            saved.write_text(json.dumps(record))
            self.assertIsNone(defense_times(match))
            (tactics / "pitch.jpg").touch()
            events.append({"image": "pitch.jpg", "page": "resumed-match-clock", "event": "verified", "time": stamps[2]})
            (tactics / "events.jsonl").write_text("\n".join(json.dumps(e) for e in events))
            self.assertEqual(defense_times(match), (31, 7))

    def test_player_scroll_reuses_one_move_and_rechecks_between_wheel_steps(self):
        window = {"pid": 7, "id": 19, "bounds": {"X": 0, "Y": 0, "Width": 1120, "Height": 655},
                  "owner": session.OWNER, "onscreen": True}
        info = {"front": 7, "windows": [window]}
        with tempfile.TemporaryDirectory() as tmp, patch.object(session.subprocess, "run") as move, \
                patch.object(session, "read_info", return_value=info) as info_read, \
                patch.object(session, "screen_point_owner", return_value=7) as owner, \
                patch.object(session.ctypes, "CDLL") as framework, patch.object(session.time, "sleep"):
            stop = Path(tmp) / "STOP"
            cg = framework.return_value
            cg.CGEventCreateScrollWheelEvent2.return_value = 1
            def scroll():
                session.scroll_down_at(window, (111, 433), (1120, 655), steps=8, stop_file=stop)
            scroll()
            self.assertEqual(cg.CGEventPost.call_count, 8)
            self.assertEqual(info_read.call_count, 7)
            move.assert_called_once()
            for failure in ("stop", "focus", "cover"):
                cg.CGEventPost.reset_mock()
                info_read.return_value = info
                owner.return_value = 7
                def after_first(*_):
                    if failure == "stop":
                        stop.touch()
                    elif failure == "focus":
                        info_read.return_value = {**info, "front": 9}
                    else:
                        owner.return_value = 9
                cg.CGEventPost.side_effect = after_first
                with self.assertRaises(RuntimeError):
                    scroll()
                cg.CGEventPost.assert_called_once()
                stop.unlink(missing_ok=True)

    def test_slot_labels_read_known_game_font_and_enlarge_unknown_text(self):
        known = menu(("町人", 76, 357), ("不通防守", 85, 427))
        with patch.object(pc_defense, "ocr") as crop:
            self.assertEqual(pc_defense.slot_kind(known, 1), ins.MAN)
            self.assertEqual(pc_defense.slot_kind(known, 2), ins.TIGHT)
            crop.assert_not_called()
            crop.return_value = [{"text": "紧逦防守"}]
            self.assertEqual(pc_defense.slot_kind(menu(), 2), ins.TIGHT)
            crop.return_value = [{"text": "深度防守"}]
            self.assertIsNone(pc_defense.slot_kind(menu(), 2))

    def test_kickoff_through_two_verified_slots_then_resume_without_repeating(self):
        pause = menu(("比赛回放", 150, 270), ("球队阵容", 659, 616), ("返回", 110, 615))
        team = menu(("球队阵容", 110, 60), ("个别指示", 215, 231), ("返回", 110, 615))
        types = menu(("选择防守指示", 320, 70), ("盯人", 305, 280), ("紧逼防守", 305, 350))
        views = [hud(), pause, team, overview(), types, picker("本方", "CB中卫戊", "RB后卫甲"),
                 picker("对方", "CB中卫乙", "CF前锋丙", "CF前锋丁"), overview(man=True), types,
                 picker("对方", "CF前锋丙", "CF前锋丁", "LWF边锋己"), overview(man=True, tight=True),
                 overview(man=True, tight=True), team, pause, hud()]
        with tempfile.TemporaryDirectory() as tmp, patch.object(ins.time, "sleep"):
            match = Path(tmp)
            game = Mock(image=match/"game.jpg", pinned=(10, 20, {"Width": 1280}))
            game.image.touch()
            game.capture.side_effect = views
            (match / "defense.enabled").touch()
            with patch.object(ins, "ROOT", match):
                self.assertEqual(ins.prepare(game, match, match/"STOP_TAPS"), "verified")
            state = json.loads((match/"individual-instructions/progress.json").read_text())
            self.assertEqual(state["phase"], "complete")
            self.assertEqual([s["name"] for s in state["picks"][ins.MAN]], ["中卫戊", "前锋丁"])
            self.assertEqual(state["picks"][ins.TIGHT][0]["name"], "前锋丙")
            self.assertEqual(game.action.call_args_list[0].kwargs, {"key": 11})
            self.assertTrue((match/"individual-instructions"/state["overview_evidence"]).is_file())
            last = game.capture.call_count
            self.assertEqual(ins.prepare(game, match, match/"STOP_TAPS"), "verified")
            self.assertEqual(game.capture.call_count, last)
            self.assertIn("1/2", ins.verification_summary([match, match, match/"other"]))

    def test_no_tactical_inputs_without_opt_in(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(ins, "ROOT", Path(tmp)):
            path = Path(tmp)
            game = Mock(image=path/"frame.jpg", pinned=(10, 20, {}))
            game.image.touch()
            game.capture.return_value = hud()
            self.assertEqual(ins.prepare(game, path, path/"STOP_TAPS"), "disabled")
            game.action.assert_not_called()

    def test_unknown_menu_and_pregame_are_not_credited(self):
        prematch = menu(("首发阵容", 170, 135), ("前往比赛", 1020, 614), ("球队阵容", 506, 614))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            g = Mock(image=path/"frame.jpg", pinned=(10, 20, {}))
            g.image.touch()
            g.capture.return_value = prematch
            with self.assertRaisesRegex(RuntimeError, "须先确认已开球"):
                ins.prepare(g, path, path/"STOP_TAPS")
            g.action.assert_not_called()
            self.assertIn("0/1", ins.verification_summary([path]))
            self.assertIsNone(ins.pause_lineup(prematch))
        self.assertFalse(ins.confirmed(ins.slot_rows(overview(man=True))["防守1"], ins.MAN, []))

    def test_single_forward_uses_winger_and_second_pair_needs_its_own_players(self):
        players = ins.player_choices(picker("对方", "CF前锋甲", "LWF左翼乙"))
        self.assertEqual(ins.choose_player(players, "opponent", ins.MAN, [])["name"], "左翼乙")
        self.assertEqual(ins.choose_player(players, "opponent", ins.TIGHT, [{"side": "opponent", "name": "左翼乙"}])["name"], "前锋甲")
        row = ins.slot_rows(overview(man=True))["防守1"]
        pair = [{"side": "own", "name": "中卫戊"}, {"side": "opponent", "name": "前锋丁"}]
        self.assertTrue(ins.confirmed(row, ins.MAN, pair))
        self.assertFalse(ins.confirmed(row, ins.MAN, pair, man_pairs=2))
        own = ins.player_choices(picker("本方", "CB中卫戊", "RB后卫甲"))
        other = ins.player_choices(picker("对方", "CF前锋丁", "CB中卫乙"))
        self.assertEqual(ins.choose_player(own, "own", ins.MAN, pair, extra_pair=True)["name"], "后卫甲")
        self.assertEqual(ins.choose_player(other, "opponent", ins.MAN, pair, extra_pair=True)["name"], "中卫乙")
        self.assertIsNone(ins.picking_side(menu(("请选择球员", 350, 100))))

    def test_peak_reuses_the_same_match_until_the_next_pregame(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            log = RunState(path, mode="peak", target=2, options={})
            log.save("peak-playing", pending={"number": 1, "matches": 2, "tap_sessions": 0})
            game = Mock(image=path/"game.jpg")
            game.image.touch()
            pages = iter([["match-hud"], ["match-hud"], ["confirm-lineup", "match-hud"], ["batch-done"]])
            def navigation(game, log, identify, destinations, timeout):
                for page in next(pages):
                    decision = identify(page)
                return page, decision
            with patch.object(peak, "batch_play", side_effect=Decision), patch.object(peak, "hud_teams", return_value=None), \
                    patch.object(peak, "navigate", side_effect=navigation), \
                    patch.object(peak, "read_completion", return_value={"matches": 2}), \
                    patch.object(peak.coach_advance, "play_one", return_value={"page": "match-hud", "status": "time-limit"}) as play:
                peak.play_batch(game, log)
            self.assertEqual([c.kwargs["instruction_directory"].name for c in play.call_args_list],
                             ["match-01", "match-01", "match-02"])

    def test_picker_uses_the_correct_team_column_and_unambiguous_role_name(self):
        s = menu(("请选择本方球员", 440, 85), ("本队阵容", 230, 133), ("对方阵容", 815, 133),
                 ("CB", 130, 270), ("中卫甲", 209, 270), ("CB", 697, 270), ("中卫乙", 770, 270))
        self.assertEqual([p["name"] for p in ins.player_choices(s, "own")], ["中卫甲"])
        self.assertEqual([p["name"] for p in ins.player_choices(s, "opponent")], ["中卫乙"])

    def test_static_icon_is_reused_only_with_its_verified_image_and_menu(self):
        team = menu(("球队阵容", 110, 60))
        ImageDraw.Draw(team.image).rectangle((112, 218, 135, 232), fill=(0, 165, 245))
        with tempfile.TemporaryDirectory() as tmp, patch.object(ins.time, "sleep"):
            path = Path(tmp)
            game = Mock(image=path/"game.jpg", pinned=(10, 20, {"Width": 1280}))
            game.image.touch()
            log = RunState(path/"match"/"individual-instructions", mode="individual-instructions")
            log.save("lineup", window=list(game.pinned))
            game.capture.side_effect = [team, overview()]
            with patch.object(ins, "ICON_MAP", path/"icons"):
                ins.learn_entry(game, log, (124, 224))
                self.assertEqual(ins.saved_entry(team, "lineup"), (124, 224))
                self.assertIsNone(ins.saved_entry(menu(("球队阵容", 110, 60)), "lineup"))
                self.assertIsNone(ins.saved_entry(hud(), "lineup"))


if __name__ == "__main__":
    unittest.main()
