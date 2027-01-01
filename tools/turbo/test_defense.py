"""Offline safety checks. Does not start or stop any real service."""
import io
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import defense as app


class Defense(unittest.TestCase):
    def setUp(self):
        self.enterContext(redirect_stdout(io.StringIO()))

    def test_lock_reentry(self):
        with TemporaryDirectory() as folder:
            f = Path(folder)/"test.lock"
            with app.exclusive(f):
                self.assertTrue(app.held(f))
                with self.assertRaises(app.Blocked), app.exclusive(f):
                    self.fail("duplicate launcher")
            self.assertFalse(app.held(f))

    def test_partial_port_not_taken_over(self):
        with patch.object(app.ig,"busy", side_effect=lambda p: p == 18571), \
             patch.object(app,"platform") as platform, patch.object(app,"launch") as launch:
            with self.assertRaises(app.Blocked):
                app.start(False)
            platform.assert_not_called()
            launch.assert_not_called()

    def test_other_worktree_refused(self):
        with patch.object(app.ig,"busy",return_value=True), patch.object(app,"held",return_value=True), \
             patch.object(app.ig,"request",return_value={"source_root":str(app.ROOT.parent)}):
            with self.assertRaises(app.Blocked):
                app.owned(18672)

    def test_formal_source_refused(self):
        with self.assertRaises(app.Blocked):
            app.source({"meta":{"source_mode":"ods_replay","provenance":[{"table":"cpw_app.rt_window"}]}})

    def test_frozen_read_never_succeeds(self):
        with patch.object(app,"snapshot",return_value=(99,69,174246,True)), \
             patch.object(app.time,"monotonic",side_effect=[0,1,46]), patch.object(app.time,"sleep"):
            with self.assertRaises(app.Blocked):
                app.verify_flow()

    def test_skip_crossing_wait_for_same_complete_window(self):
        a,b,c = (9,72,204550.6,True),(10,73,170906,True),(10,73,170906,False)
        with patch.object(app,"snapshot",side_effect=[a,a,a,b,b,c,b,b]),patch.object(app.time,"sleep"):
            self.assertEqual(app.verify_flow(),b)

    def test_stop_identity_mismatch(self):
        with patch.object(app,"owned",return_value=True),patch.object(app,"worker",return_value="x"), \
             patch.object(app.host,"MARKER") as mark,patch.object(app.host,"stop") as stop, \
             patch.object(app.sp,"run") as call:
            mark.read_text.return_value='{"container":"y"}'
            with self.assertRaises(app.Blocked):
                app.stop()
            stop.assert_not_called()
            call.assert_not_called()

    def test_busy_writer_not_replaced(self):
        with patch.object(app,"owned",return_value=False),patch.object(app,"platform"),patch.object(app,"port_group"), \
             patch.object(app,"worker",return_value="id"),patch.object(app,"inputs",return_value=False), \
             patch.object(app,"launch") as launch:
            with self.assertRaises(app.Blocked):
                app.start(False)
            launch.assert_not_called()

    def test_reuse_and_open_only_after_validation(self):
        calls = []
        with patch.object(app,"owned",return_value=True),patch.object(app,"platform"),patch.object(app,"port_group"), \
             patch.object(app,"worker",return_value="id"),patch.object(app,"inputs",return_value=False), \
             patch.object(app,"marker"),patch.object(app,"launch") as launch, \
             patch.object(app,"check_features",side_effect=lambda:calls.append("features")), \
             patch.object(app,"verify_flow",side_effect=lambda:calls.append("flow")), \
             patch.object(app.os,"startfile",side_effect=lambda url:calls.append(url)):
            app.start(True)
            launch.assert_not_called()
            self.assertEqual(calls,["features","flow",app.URL])


    def test_platform_does_not_control_other_projects(self):
        with patch.object(app,"docker") as docker:
            names = [n for group in app.GROUPS for n in group]
            docker.side_effect = ["local", "\n".join(
                f"/cpw-{n} another-project cpw-network exited none" for n in names)]
            with self.assertRaises(app.Blocked):
                app.platform(True)
            self.assertEqual([c.args[0] for c in docker.call_args_list], ["version","inspect"])

    def test_status_never_starts_containers(self):
        with patch.object(app,"docker") as docker:
            names = [n for group in app.GROUPS for n in group]
            docker.side_effect = ["local", "\n".join(
                f"/cpw-{n} cpw-data-platform cpw-network exited healthy" for n in names)]
            with self.assertRaises(app.Blocked):
                app.platform(False)
            self.assertEqual([c.args[0] for c in docker.call_args_list], ["version","inspect"])

    def test_start_existing_stopped_mysql_by_name(self):
        with patch.object(app,"docker") as docker,patch.object(app.ig,"busy",return_value=True), \
             patch.object(app.cluster.base,"get",return_value={"taskmanagers":1}):
            names = [n for group in app.GROUPS for n in group]
            docker.side_effect = ["local", "\n".join(
                f"/cpw-{n} cpw-data-platform cpw-network " +
                ("exited unhealthy" if n=="mysql" else "running healthy") for n in names),
                "cpw-mysql","/cpw-mysql cpw-data-platform cpw-network running healthy"]
            app.platform(True)
            self.assertEqual(docker.call_args_list[2].args, ("start","cpw-mysql"))


if __name__ == "__main__":
    unittest.main()
