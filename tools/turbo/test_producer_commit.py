"""Check the ACK ambiguity case without a Kafka outage."""
import pytest
from producer import committed


class Cursor:
    def __init__(self, row):
        self.row = row

    def execute(self, sql, params):
        assert params == (1789172100000,)*2
        assert "s.logical_window=%s AND i.logical_window=%s" in sql

    def fetchone(self):
        return self.row


def test_ack_timeout_commit():
    success = (440,5211360,"complete","2026-12-31T19:07:51.779")
    assert committed(Cursor(success),1789172100000,5211360,439) == success
    assert committed(Cursor(None),1789172100000,5211360,439) is None


@pytest.mark.parametrize("row", [
    (440,5211359,"complete","time"),
    (439,5211360,"complete","time"),
    (440,5211360,"consuming","time"),
    (440,5211360,"complete",None),
])
def test_reject_invalid_receipts(row):
    with pytest.raises(RuntimeError, match="incomplete commit"):
        committed(Cursor(row),1789172100000,5211360,439)


@pytest.mark.parametrize("uncertain", [True,False])
def test_resume_during_commit(monkeypatch,uncertain):
    import producer
    times=iter([100, 5100, 5100.1])
    receipts=iter([None,None,(440,5211360,"complete","time")])
    monkeypatch.setattr(producer.time,"monotonic",lambda: next(times))
    monkeypatch.setattr(producer.time,"sleep",lambda _:None)
    monkeypatch.setattr(producer,"committed",lambda *args:next(receipts))
    assert producer.wait_commit(None,1,5211360,439,uncertain)[0]==440


@pytest.mark.parametrize("uncertain", [True,False])
def test_missing_receipt_times_out(monkeypatch,uncertain):
    import producer
    times=iter(range(200))
    monkeypatch.setattr(producer.time,"monotonic",lambda:next(times))
    monkeypatch.setattr(producer.time,"sleep",lambda _:None)
    monkeypatch.setattr(producer,"committed",lambda *args:None)
    with pytest.raises(TimeoutError):
        producer.wait_commit(None,1,5211360,439,uncertain)
