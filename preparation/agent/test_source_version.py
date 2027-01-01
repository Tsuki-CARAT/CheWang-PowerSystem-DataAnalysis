from source_execution import source_questions, explicit_sources


def test_explicit_v5_survives_multi_source_split():
    q = "Hive全市2026-09-07日充电量，实时全市最新负荷，v5全市预测评估指标"
    parts = source_questions(q, explicit_sources(q))
    assert "v5" in parts["forecast"]
    assert "2026-09-07" in parts["forecast"]


def test_explicit_v5_survives_single_source_split():
    q = "v5全市2026-09-07预测评估指标"
    assert "v5" in source_questions(q, explicit_sources(q))["forecast"]
