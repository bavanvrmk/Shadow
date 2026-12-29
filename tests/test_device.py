from unittest.mock import Mock, patch

import pytest

from core.agent.device import parse, adjust
from core.agent.registry import ToolError
from core.agent.service import Service


@pytest.mark.parametrize("text,device,mode,amount", [
    ("Turn down my device volume.", "volume", "lower", 10),
    ("Could you increase volume by five percent?", "volume", "raise", 5),
    ("Set the brightness to thirty-five percent", "brightness", "set", 35),
    ("Turn my screen brightness up", "brightness", "raise", 10),
    ("Make the display dimmer", "brightness", "lower", 10),
    ("Lower volume to 20%", "volume", "set", 20),
])
def test_device_commands(text, device, mode, amount):
    assert parse(text) == dict(device=device, mode=mode, amount=amount)


@pytest.mark.parametrize("text", ["Do not turn down volume", "set volume to 101%",
                                  "increase brightness and open Spotify", "type decrease volume",
                                  "set volume", "turn down Spotify volume", "volume of a cube"])
def test_not_a_direct_command(text):
    assert parse(text) is None


def test_single_point_requires_readback():
    request = "increase brightness by 1%"
    read, write = Mock(side_effect=[70,70,71]), Mock()
    with patch("core.agent.device.controls", return_value=(read,write)):
        result = adjust(dict(guided=True, objective=request), parse(request), lambda:False)
        write.assert_called_once_with(71)
        assert result.evidence[0]["current"] == 71


def test_cancel_and_target_guard():
    request = "increase brightness"
    state = dict(guided=True, objective=request)
    write = Mock()
    with patch("core.agent.device.controls", return_value=(lambda:30, write)):
        with pytest.raises(ToolError):
            adjust(state, parse(request), lambda:True)
        with pytest.raises(ToolError):
            adjust(state, parse("increase volume"), lambda:False)
        write.assert_not_called()


def test_service_uses_verified_tool_without_model(tmp_path):
    model = Mock(side_effect=AssertionError)
    service = Service(tmp_path, desktop_model=model, visual_verifier=model)
    write = Mock()
    with patch("core.agent.device.controls", return_value=(Mock(side_effect=[4,0]),write)):
        task = service.command_task("Turn down my device volume.", voice=True)
        service._threads[task["id"]].join(5)
        final = service.store.get(task["id"])
        assert final["status"] == "completed", final["unresolved"]
        write.assert_called_once_with(0)
        model.assert_not_called()
