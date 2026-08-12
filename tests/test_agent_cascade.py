from server.main import _run_fast_intent_router


def test_fast_intent_router_hero():
    res = _run_fast_intent_router("请生成一个 Hero 首屏区块，并改成暗色风格")
    assert res["intent"] == "section_generation"
    assert res["recommendedRecipe"] == "hero_split"
    assert res["tokenStrategy"] == "dark"


def test_fast_intent_router_bento():
    res = _run_fast_intent_router("插入 Bento Grid 特性列表")
    assert res["intent"] == "section_generation"
    assert res["recommendedRecipe"] == "bento_grid"
    assert res["tokenStrategy"] == "light"


def test_fast_intent_router_general():
    res = _run_fast_intent_router("把按钮文字调整为提交")
    assert res["intent"] == "general_modification"
    assert res["recommendedRecipe"] is None
