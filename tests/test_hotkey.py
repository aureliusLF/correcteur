from correcteur.hotkey import CMD, DoubleCopyDetector


def seq(d, events):
    """events : liste de (jeton, appui?, t). Retourne les instants de déclenchement."""
    return [t for key, down, t in events if d.feed(key, down, t)]


def copy(t, ctrl="ctrl_l"):
    return [("c", True, t), ("c", False, t + 0.03)]


def test_double_ctrl_c_ctrl_held():
    d = DoubleCopyDetector(0.5)
    assert seq(d, [("ctrl_l", True, 0), *copy(0.1), *copy(0.3)]) == [0.3]


def test_ctrl_released_between_presses():
    d = DoubleCopyDetector(0.5)
    ev = [
        ("ctrl_l", True, 0),
        *copy(0.1),
        ("ctrl_l", False, 0.15),
        ("ctrl_r", True, 0.2),
        *copy(0.35),
    ]
    assert seq(d, ev) == [0.35]


def test_too_slow():
    d = DoubleCopyDetector(0.5)
    assert seq(d, [("ctrl_l", True, 0), *copy(0.1), *copy(0.9)]) == []


def test_other_key_between_resets():
    d = DoubleCopyDetector(0.5)
    ev = [
        ("ctrl_l", True, 0),
        *copy(0.1),
        ("other:47", True, 0.2),
        ("other:47", False, 0.22),
        *copy(0.3),
    ]
    assert seq(d, ev) == []


def test_autorepeat_is_not_a_second_press():
    d = DoubleCopyDetector(0.5)
    ev = [("ctrl_l", True, 0), ("c", True, 0.1), ("c", True, 0.2), ("c", True, 0.3)]
    assert seq(d, ev) == []
    assert not d.feed("c", True, 0.35, repeat=True)


def test_c_without_modifier_ignored():
    d = DoubleCopyDetector(0.5)
    assert seq(d, [*copy(0.0), *copy(0.1)]) == []


def test_alt_or_altgr_blocks():
    d = DoubleCopyDetector(0.5)
    assert seq(d, [("ctrl_l", True, 0), ("alt_r", True, 0), *copy(0.1), *copy(0.2)]) == []


def test_shift_allowed_for_terminals():
    d = DoubleCopyDetector(0.5)
    assert seq(d, [("ctrl_l", True, 0), ("shift_l", True, 0), *copy(0.1), *copy(0.2)]) == [0.2]


def test_triple_press_triggers_once():
    d = DoubleCopyDetector(0.5)
    assert seq(d, [("ctrl_l", True, 0), *copy(0.1), *copy(0.2), *copy(0.3)]) == [0.2]


def test_mac_uses_cmd_and_ignores_ctrl():
    d = DoubleCopyDetector(0.5, primary=CMD)
    assert seq(d, [("cmd_l", True, 0), *copy(0.1), *copy(0.2)]) == [0.2]
    d = DoubleCopyDetector(0.5, primary=CMD)
    assert seq(d, [("ctrl_l", True, 0), *copy(0.1), *copy(0.2)]) == []
    d = DoubleCopyDetector(0.5, primary=CMD)
    assert seq(d, [("cmd_l", True, 0), ("ctrl_l", True, 0), *copy(0.1), *copy(0.2)]) == []


def test_pause():
    d = DoubleCopyDetector(0.5)
    d.paused = True
    assert seq(d, [("ctrl_l", True, 0), *copy(0.1), *copy(0.2)]) == []
