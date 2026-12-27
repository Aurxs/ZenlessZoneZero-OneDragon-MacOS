"""委托助手的原生手柄对话与战斗模式。"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

import numpy as np

from zzz_od.application.commission_assistant.commission_assistant_config import (
    DialogOptionEnum,
    StoryMode,
)
from zzz_od.operation.gamepad.battle_assistant import MacBattleAssistantSession
from zzz_od.operation.gamepad.dialog import GamepadChooseDialogOption
from zzz_od.operation.gamepad.focus import has_filled_highlight
from zzz_od.operation.gamepad.simulation_preset import read_preset_area

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from one_dragon.base.operation.operation_round_result import OperationRoundResult
    from zzz_od.application.commission_assistant.commission_assistant_app import (
        CommissionAssistantApp,
    )
    from zzz_od.context.zzz_context import ZContext


def foreground_game(ctx: ZContext) -> bool:
    """按采集窗口所属进程判断前台，避免后台自动对话。"""
    from AppKit import NSWorkspace

    window = ctx.controller.window_capture.window
    active = NSWorkspace.sharedWorkspace().frontmostApplication()
    return window is not None and active is not None and active.processIdentifier() == window.pid


def read_dialog(ctx: ZContext, screen: MatLike) -> tuple[str, list[str]] | None:
    """只接受底部黑色台词面板，右侧选项需有唯一黄焦与同行 A。"""
    panel = read_preset_area(ctx, screen, '手柄-对话框', '迷失之地-大世界')
    if panel is None:
        return None
    image, words = panel
    body = image[60:240, 20:-20]
    if not body.size or np.mean(np.max(body, axis=2) < 80) < 0.65:
        return None
    speakers = [text for text, matches in words.items() for match in matches
                if match.center.y < 65 and 470 < match.center.x < 670 and text.strip()]
    if len(speakers) != 1:
        return None
    text = ''.join(word.strip() for word, matches in words.items()
                   if matches.max and 75 < matches.max.center.y < 200)
    signature = f'{speakers[0]}|{text}'
    options = read_preset_area(ctx, screen, '手柄-对话选项带', '大世界')
    if options is None:
        return None
    crop, options_ocr = options
    rows = [(word, m) for word, matches in options_ocr.items() for m in matches
            if word.strip() not in ('', 'A') and 100 <= m.x <= 215]
    focused = [m for _, m in rows if has_filled_highlight(crop, m.rect, 'yellow')]
    if not focused:
        return signature, []
    if len(focused) != 1:
        return None
    current = focused[0]
    prompts = list(options_ocr.get('A', ())) or list(ctx.tm.match_template(
        crop, 'ios_gamepad', 'dialog_a', threshold=0.8,
    ))
    if not any(m.x + m.w < current.x and abs(m.center.y - current.center.y) <= 35 for m in prompts):
        return None
    choices = [word for word, m in sorted(rows, key=lambda row: row[1].center.y) if abs(m.x - current.x) <= 40]
    if len(set(choices)) != len(choices):
        return None
    return signature, choices


class MacCommissionSession:
    """复用原应用轮询和独立助手保护，界面间隔不影响实时战斗。"""

    def __init__(self, app: CommissionAssistantApp) -> None:
        self.app: CommissionAssistantApp = app
        self.ctx: ZContext = app.ctx
        self.mode: int = 0
        self.battle: MacBattleAssistantSession | None = None
        self.last_frame: float = -1
        self.last_action: float = 0
        self.last_text: str = ''
        self.repeats: int = 0

    def close(self) -> None:
        if self.battle is not None:
            self.battle.close()
            self.battle = None
        self.mode = 0

    def tick(self) -> OperationRoundResult:
        app = self.app
        ctx = self.ctx
        config = app.config
        if config.pause_in_background and not foreground_game(ctx):
            if self.battle is not None:
                self.battle.pause()
            return app.round_wait('等待游戏切换至前台', wait=0.5)
        mode = app.run_mode
        if mode != self.mode:
            self.close()
            ctx.controller.resume_input()
            self.mode = mode
            if mode:
                ctx.auto_battle_context.init_auto_op(
                    sub_dir='auto_battle' if mode == 2 else 'dodge',
                    op_name=config.auto_battle if mode == 2 else config.dodge_config,
                )
                if ctx.auto_battle_context.auto_op is None:
                    return app.round_fail('委托助手战斗策略未加载')
                self.battle = MacBattleAssistantSession(ctx)
        if self.battle is not None:
            if self.battle.update(app.last_screenshot):
                ctx.auto_battle_context.check_battle_state(app.last_screenshot, app.last_screenshot_time)
            return app.round_wait(wait_round_time=ctx.battle_assistant_config.screenshot_interval)
        interval = max(config.dialog_click_interval, ctx.macos_config.menu_action_interval_ms / 1000, 0.1)
        if (app.last_screenshot is None or app.last_screenshot_time <= self.last_frame
                or time.monotonic() - self.last_action < interval):
            return app.round_wait('等待对话新帧', wait=0.1)
        self.last_frame = app.last_screenshot_time
        dialog = read_dialog(ctx, app.last_screenshot)
        if dialog is None:
            return app.round_wait('等待手柄对话', wait=max(0.1, config.sleep_after_empty_screen))
        signature, choices = dialog
        if not choices and (config.story_mode != StoryMode.CLICK.value.value or not app.round_by_find_area(
            app.last_screenshot, '迷失之地-大世界', '手柄-对话推进',
        ).is_success):
            return app.round_wait('等待普通对话推进提示', wait=interval)
        identity = f'{signature}|{choices}'
        if identity != self.last_text:
            self.repeats = 0
            self.last_text = identity
        if self.repeats >= (1 if choices else 3):
            return app.round_wait('等待对话变化', wait=interval)
        self.repeats += 1
        if choices:
            index = 0 if config.dialog_option == DialogOptionEnum.FIRST.value.value else -1
            result = GamepadChooseDialogOption(ctx, choices[index], single_confirmation=True).execute()
            if not result.success:
                return app.round_by_op_result(result)
        else:
            ctx.controller.btn_tap('south')
        self.last_action = time.monotonic()
        return app.round_wait('已推进手柄对话', wait=interval)
