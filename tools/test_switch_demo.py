"""No live stops here. Exercise ownership and cancellation with isolated fakes."""
from unittest.mock import patch
import pytest
import integrated as ig
import switch_demo as sd


@pytest.mark.parametrize("mode,interval,seconds",[("fast",900,5),("complete",10,0)])
def test_modes(mode,interval,seconds):
    assert sd.MODES[mode]==ig.sampling(mode)==(interval,seconds)


def test_avoid_ambiguous_jobs():
    with patch.object(sd.demo,"demo_jobs",return_value=[{},{}]):
        with pytest.raises(RuntimeError,match="不唯一"):
            sd.find_owner()


def test_decline_and_same_mode():
    owner=(sd.ROOT,{"interval":10,"window_seconds":0,"producer":{"pid":1}})
    with patch.object(sd,"find_owner",return_value=owner),patch.object(ig,"busy",return_value=False), \
         patch.object(sd.demo,"alive",return_value=True),patch.object(sd,"stop_verified") as stop, \
         patch.object(sd,"start_new") as start:
        assert sd.switch("complete",sd.ROOT,{}) is None
        with pytest.raises(sd.Cancelled):
            sd.switch("fast",sd.ROOT,{},confirm=lambda _: "n")
        stop.assert_not_called()
        start.assert_not_called()


def test_preflight_failure_keeps_stream():
    with patch.object(sd,"find_owner",return_value=(sd.ROOT,{"interval":900,"window_seconds":5})), \
         patch.object(ig,"busy",return_value=False),patch.object(sd,"stop_verified") as stop, \
         patch.object(sd,"preflight",side_effect=RuntimeError("not ready")):
        with pytest.raises(RuntimeError,match="not ready"):
            sd.switch("complete",sd.ROOT,{},confirm=lambda _: "y")
        stop.assert_not_called()


def test_previous_window_is_not_the_new_mode():
    def response(seq):
        return {"meta":{"source_mode":"continuous_demo","status":"running"},
                "data":{"demo":{"sequence_no":seq,"ingest":{"sample_interval":10,"target_seconds":0}}}}
    with patch.object(sd.demo,"load_state",return_value={"start_sequence":8,"phase":"running"}), \
         patch.object(ig,"request",side_effect=[response(8),response(9)]) as req,patch.object(ig.time,"sleep"):
        assert ig.await_source(18470,"complete")==response(9)
        assert req.call_count==2
