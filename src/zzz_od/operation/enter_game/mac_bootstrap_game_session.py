"""先确认输入模式，再用有限启动点击切入原生手柄界面。"""

from __future__ import annotations

import os
import tempfile
import time
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar

import cv2

from one_dragon.base.geometry.rectangle import Rect
from one_dragon.base.operation.application import application_const
from one_dragon.base.operation.operation import Operation
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.utils.log_utils import log
from zzz_od.application.coffee import coffee_app_const
from zzz_od.application.coffee.coffee_config import CoffeeTransportPoint
from zzz_od.application.daily_signin import daily_signin_const
from zzz_od.application.ridu_weekly import ridu_weekly_const
from zzz_od.application.scratch_card import scratch_card_const
from zzz_od.operation.gamepad.focus import has_filled_highlight

if TYPE_CHECKING:
    from one_dragon.base.operation.operation_result import OperationResult

    from one_dragon.base.controller.macos.macos_bootstrap_pointer import (
        MacBootstrapPointer,
    )
    from one_dragon.base.matcher.match_result import MatchResultList
    from one_dragon.base.operation.operation_round_result import OperationRoundResult
    from zzz_od.context.zzz_context import ZContext


class MacBootstrapGameSession(Operation):
    """准备已采集的会话及已保存账号登录，成功前必须看见手柄大世界。"""

    SCREEN_NAME: ClassVar[str] = 'Mac启动'

    def __init__(
        self, ctx: ZContext, pointer: MacBootstrapPointer | None = None,
    ) -> None:
        """构造不访问原生窗口，不发送输入；指针在确认触屏路径后才创建。"""
        super().__init__(
            ctx, op_name='准备 Mac 手柄游戏会话', need_check_game_win=False,
            timeout_seconds=35,
        )
        self._injected_pointer: MacBootstrapPointer | None = pointer
        self._pointer: MacBootstrapPointer | None = pointer
        self._sent_actions: set[str] = set()
        self._last_action_time: float = 0
        self._unknown_frames: int = 0
        self._gamepad_confirmed: bool = False
        self._area_ocr: dict[str, dict[str, MatchResultList]] = {}
        self._timing_initialized: bool = False
        self._cold_start: bool = False
        self._startup_wait_until: float | None = None
        self._login_wait_until: float | None = None

    def handle_init(self) -> None:
        """每次顶层应用重新识别模式，不沿用上次运行的确认结果。"""
        self._pointer = self._injected_pointer
        self._sent_actions.clear()
        self._last_action_time = 0
        self._unknown_frames = 0
        self._gamepad_confirmed = False
        self._area_ocr.clear()
        self._initialize_timing()

    def _initialize_timing(self) -> None:
        """仅本次确实启动游戏时放行有限的被动等待，不放宽点击条件。"""
        self._cold_start = getattr(self.ctx.controller, 'started_game_this_run', False) is True
        self._startup_wait_until = time.time() + 60 if self._cold_start else None
        self._login_wait_until = None
        self.timeout_seconds = 155 if self._cold_start else 35
        self._timing_initialized = True

    def _read_area(self, name: str) -> dict[str, MatchResultList]:
        """只读取平台已建档区域，每轮每个区域最多识别一次。"""
        if name not in self._area_ocr:
            area = self.ctx.screen_loader.get_area(self.SCREEN_NAME, name)
            if area is None:
                raise ValueError(f'缺少 Mac 启动区域：{name}')
            if self.last_screenshot is None:
                return {}
            self._area_ocr[name] = self.ctx.ocr.crop_and_run_ocr(
                self.last_screenshot, area.rect,
            )
        return self._area_ocr[name]

    def _text_rect(self, area_name: str, target: str) -> Rect | None:
        """完整匹配目标文字，返回游戏内容中的坐标。"""
        area = self.ctx.screen_loader.get_area(self.SCREEN_NAME, area_name)
        if area is None:
            raise ValueError(f'缺少 Mac 启动区域：{area_name}')
        for text, matches in self._read_area(area_name).items():
            if target in text.replace(' ', '') and matches.max is not None:
                rect = matches.max.rect
                return Rect(
                    rect.x1 + area.x1, rect.y1 + area.y1,
                    rect.x2 + area.x1, rect.y2 + area.y1,
                )
        return None

    def _has_text(self, area_name: str, target: str) -> bool:
        """检查固定区域是否出现完整目标文字。"""
        return self._text_rect(area_name, target) is not None

    def _area_found(self, name: str) -> bool:
        """模板或文字标识沿用框架匹配，不把无匹配能力的点击区当证据。"""
        return self.round_by_find_area(
            self.last_screenshot, self.SCREEN_NAME, name,
        ).is_success

    def _wait_after_action(self, action: str) -> OperationRoundResult:
        """同一步不连点；五秒仍未变化时明确停止。"""
        if time.time() - self._last_action_time >= 5:
            return self._failure_with_evidence('动作后等待', f'{action}后画面没有按预期变化，已停止准备')
        return self.round_wait(f'等待{action}后的新画面', wait=0.4)

    def _failure_with_evidence(
        self, phase: str, status: str, *, use_frame: bool = True,
    ) -> OperationRoundResult:
        """失败时只保存当前有效帧到本机私有临时目录，不记录识别文字。"""
        frame_status = '无有效新帧'
        frame_current = (use_frame and self.ctx.is_game_window_ready and self.last_screenshot is not None
                         and self.last_screenshot_time > self._last_action_time)
        if frame_current:
            try:
                image = cv2.cvtColor(self.last_screenshot, cv2.COLOR_RGB2BGR)
                ok, encoded = cv2.imencode('.png', image)
                if not ok:
                    raise ValueError('PNG 编码失败')
                directory = Path(tempfile.mkdtemp(prefix='zzz-bootstrap-', dir='/tmp'))
                path = directory / 'failure.png'
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, 'wb') as output:
                    output.write(encoded.tobytes())
                frame_status = str(path)
            except Exception as error:
                frame_status = '保存失败'
                log.warning('Mac 启动失败截图保存失败：%s', type(error).__name__)
        log.warning(
            'Mac 启动失败 phase=%s cold_start=%s unknown_frames=%s attempted_actions=%s frame=%s',
            phase, self._cold_start, self._unknown_frames, sorted(self._sent_actions),
            frame_status,
        )
        return self.round_fail(status)

    def after_operation_done(self, result: OperationResult) -> None:
        """框架超时也记录阶段，但不把可能过期的帧当作当前画面。"""
        if not result.success and result.status == Operation.STATUS_TIMEOUT:
            self._failure_with_evidence('流程超时', result.status, use_frame=False)
        super().after_operation_done(result)

    def _send_action(
        self, action: str, *, area_name: str | None = None,
        target: str | None = None, gamepad_key: str | None = None,
    ) -> OperationRoundResult:
        """每个有副作用的步骤最多执行一次，只使用已确认的区域或手柄键。"""
        if not self.ctx.run_context.is_context_running:
            return self.round_fail('准备已暂停或停止，未发送启动输入')
        if action in self._sent_actions:
            return self._wait_after_action(action)
        self._startup_wait_until = None
        self._sent_actions.add(action)
        # 画面可能在鼠标恢复前已经更新，不能要求静态 UI 再生成一帧。
        self._last_action_time = time.time()
        try:
            if gamepad_key is not None:
                self.ctx.controller.btn_tap(gamepad_key)
            else:
                if area_name is None:
                    return self.round_fail('启动点击没有指定区域')
                area = self.ctx.screen_loader.get_area(self.SCREEN_NAME, area_name)
                if area is None:
                    return self.round_fail(f'缺少 Mac 启动区域：{area_name}')
                rect = area.rect if target is None else self._text_rect(area_name, target)
                if rect is None:
                    return self.round_fail(f'启动点击未找到目标：{target}')
                if self._pointer is None:
                    from one_dragon.base.controller.macos.macos_bootstrap_pointer import (
                        MacBootstrapPointer,
                    )

                    controller = self.ctx.controller
                    points = getattr(controller.macos_config,'capture_top_inset_points',0)
                    if controller.macos_config.capture_auto_top_inset:
                        self._pointer = MacBootstrapPointer(
                            controller.window_capture.window,
                            window_capture=controller.window_capture,
                            auto_top_inset=True, foreground=True,
                        )
                    elif points:
                        self._pointer = MacBootstrapPointer(
                            controller.window_capture.window,window_capture=controller.window_capture,
                            top_inset_points=points,foreground=True,
                        )
                    else:
                        self._pointer = MacBootstrapPointer(
                            controller.window_capture.window,
                            window_capture=controller.window_capture,
                            top_inset_pixels=controller.macos_config.capture_top_inset_pixels,
                            foreground=True,
                        )
                if not self._pointer.click(rect.center.x, rect.center.y):
                    return self.round_fail(f'{action}的定向点击未完成')
        except Exception as error:
            log.error('Mac 启动动作失败：%s', action, exc_info=True)
            return self.round_fail(f'{action}失败：{error}')
        self._unknown_frames = 0
        return self.round_wait(f'已{action}，等待截图确认', wait=0.8)

    @operation_node(
        name='准备手柄会话', is_start_node=True, screenshot_before_round=False,
    )
    def prepare_session(self) -> OperationRoundResult:
        """按当帧证据推进，未知画面等待有限次数后失败。"""
        if not self._timing_initialized:
            self._initialize_timing()
        if not self.ctx.is_game_window_ready:
            if (self._startup_wait_until is not None
                    and self.ctx.controller.gamepad.is_connected
                    and self.ctx.controller.window_capture.diagnostics().running):
                # 冷启动切换画面可能短暂无帧；沿用原等待上限，不发送任何输入。
                return self._wait_for_known_screen()
            return self.round_fail('未连接 Mac 游戏窗口，请先在 PlayCover 中打开游戏')
        if not self.ctx.controller.gamepad.is_connected:
            return self.round_fail('Mac 手柄连接不可用，未执行启动点击')
        self.screenshot()
        if self.last_screenshot is None:
            return self._failure_with_evidence('采集', 'Mac 游戏截图不可用，未执行启动点击')
        if self.last_screenshot.shape != (1080, 1920, 3):
            return self.round_fail('Mac 启动截图不是标准 1920×1080，未执行启动点击')
        if self.last_screenshot_time <= self._last_action_time:
            if self._login_wait_until is not None:
                return self._wait_for_login()
            return self._wait_after_action('启动动作')
        self._area_ocr.clear()
        try:
            return self._prepare_from_screen()
        except ValueError as error:
            return self.round_fail(str(error))

    def _prepare_from_screen(self) -> OperationRoundResult:
        """按正面证据选择手柄登录、触屏设置和返回路径。"""
        if getattr(self.ctx.run_context, 'current_app_id', None) == coffee_app_const.APP_ID:
            from zzz_od.operation.gamepad.coffee_menu import coffee_already_drunk_prompt

            if coffee_already_drunk_prompt(self):
                config = self.ctx.run_context.get_config(
                    app_id=coffee_app_const.APP_ID,
                    instance_idx=self.ctx.current_instance_idx,
                    group_id=application_const.DEFAULT_GROUP_ID,
                )
                if config.transport_point == CoffeeTransportPoint.POINT_1.value.value:
                    return self.round_success('已确认六分街的今日已喝手柄提示')
        if getattr(self.ctx, 'macos_resume_signin_reward', False):
            # 仅显式续接已确认的签到奖励或结果页，未知画面不能继续。
            from zzz_od.operation.gamepad.signin import GamepadDailySignIn

            signin = GamepadDailySignIn(self.ctx, 'trigrams_collection', resume_from_reward=True)
            signin.last_screenshot = self.last_screenshot
            if signin._reward_visible() or signin._result_visible():
                return self.round_success('已确认签到奖励或结果页面')
            return self.round_fail('未确认签到奖励或结果页面，未发送输入')
        if getattr(self.ctx.run_context, 'current_app_id', None) == daily_signin_const.APP_ID:
            from zzz_od.operation.gamepad.scratch_card import GamepadScratchCard

            scratch_card = GamepadScratchCard(self.ctx)
            scratch_card.last_screenshot = self.last_screenshot
            if scratch_card.can_resume_open_card():
                config = self.ctx.run_context.get_config(
                    app_id=daily_signin_const.APP_ID,
                    instance_idx=self.ctx.current_instance_idx,
                    group_id=self.ctx.run_context.current_group_id,
                )
                if config.selected_sign == scratch_card_const.APP_ID:
                    return self.round_success('已确认报刊亭手柄刮刮卡页面')
        if getattr(self.ctx.run_context, 'current_app_id', None) == ridu_weekly_const.APP_ID:
            from zzz_od.operation.gamepad.rewards_weekly import GamepadRiduWeekly

            weekly = GamepadRiduWeekly(self.ctx)
            weekly.last_screenshot = self.last_screenshot
            if weekly._weekly_visible():
                return self.round_success('已确认丽都周纪领奖页面')
            if weekly._daily_visible():
                return self.round_success('已确认快捷手册日常，继续周纪领奖')
        if getattr(self.ctx, 'macos_resume_lost_void', False):
            if '继续战线肃清' in self._sent_actions and self.ctx.lost_void.in_normal_world(self.last_screenshot):
                self.ctx.macos_lost_void_resumed = True
                self.save_screenshot(prefix='macos_lost_void_resumed')
                return self.round_success('已确认续接战线肃清局内场景')
            interrupted = self._prepare_interrupted_challenge()
            if interrupted is not None:
                return interrupted
            if self.round_by_find_area(self.last_screenshot, '大世界-普通', '快捷手册').is_success:
                return self.round_fail('未发现可续接的战线肃清，未开始新挑战')
        else:
            interrupted = self._prepare_interrupted_challenge()
            if interrupted is not None:
                return interrupted
        if self.round_by_find_area(
            self.last_screenshot, '大世界-普通', '快捷手册',
        ).is_success:
            if self._has_text('大世界-手柄提示', 'LT') or self._area_found('大世界-手柄LT图标'):
                return self.round_success('已截图确认手柄大世界')

        if '退出编队管理' in self._sent_actions:
            from zzz_od.operation.gamepad.function_guide import GamepadOpenFunction

            if GamepadOpenFunction(self.ctx, '预备编队').is_guide_visible(self.last_screenshot):
                return self._send_action('退出编队功能导览', gamepad_key='east')
            return self._wait_after_action('退出编队管理')

        if self._area_found('大世界-触屏操作') and self._area_found('大世界-菜单'):
            return self._send_action('打开触屏菜单', area_name='大世界-菜单')

        if self._area_found('快捷手册-触屏关闭') and all(
            self._has_text('快捷手册-顶部标签', text) for text in ('目标', '日常', '训练')
        ):
            return self._send_action('关闭触屏快捷手册', area_name='快捷手册-触屏关闭')

        # 已实测的恶名狩猎挑战入口可在中断后保留；只识别完整页面后复用原返回节点。
        area = self.ctx.screen_loader.get_area('恶名狩猎', '手柄-页面文字')
        if area is not None:
            words = self.ctx.ocr.crop_and_run_ocr(self.last_screenshot, area.rect)
            text = ''.join(words).replace(' ', '')
            if all(word in text for word in ('挑战等级', '剩余奖励次数', '周期剩余时间', '相关代理人', '下一步', 'LS')):
                from zzz_od.operation.gamepad.notorious_hunt import (
                    GamepadHuntBackToWorld,
                )

                return self.round_by_op_result(GamepadHuntBackToWorld(self.ctx).execute())

        # 已知手柄功能导览意外中断时，先沿原退出流程回到大世界。
        if self.round_by_find_area(self.last_screenshot, '功能导览', '标题').is_success:
            area = self.ctx.screen_loader.get_area('功能导览', '手柄-卡片')
            if area is not None:
                words = self.ctx.ocr.crop_and_run_ocr(self.last_screenshot, area.rect)
                text = ''.join(words).replace(' ', '')
                if all(word in text for word in ('商城', '仓库', '情报板')):
                    from zzz_od.operation.gamepad.intel_board import (
                        GamepadIntelBackToWorld,
                    )

                    return self.round_by_op_result(GamepadIntelBackToWorld(self.ctx).execute())

        if self.round_by_find_area(self.last_screenshot, '情报板', '手柄-筛选标题').is_success:
            area = self.ctx.screen_loader.get_area('情报板', '手柄-筛选条件')
            if area is not None:
                words = self.ctx.ocr.crop_and_run_ocr(self.last_screenshot, area.rect)
                text = ''.join(words).replace(' ', '')
                if all(word in text for word in ('恶名狩猎', '专业挑战室')):
                    from zzz_od.operation.gamepad.intel_board import (
                        GamepadIntelBackToWorld,
                    )

                    return self.round_by_op_result(GamepadIntelBackToWorld(self.ctx).execute())

        # 代行完成后周期上限弹窗可能跨进程保留，不能重新出战。
        from zzz_od.operation.gamepad.intel_board import (
            GamepadIntelBackToWorld,
            GamepadIntelSettlement,
            intel_limit_popup_visible,
        )

        if intel_limit_popup_visible(self.ctx, self.last_screenshot):
            settled = GamepadIntelSettlement(self.ctx).execute()
            if not settled.success:
                return self.round_by_op_result(settled)
            return self.round_by_op_result(GamepadIntelBackToWorld(self.ctx).execute())

        login_result = self._prepare_login()
        if login_result is not None:
            return login_result

        event_result = self._prepare_login_event()
        if event_result is not None:
            return event_result

        if self._has_text('输入-UI布局', 'UI布局'):
            if self._has_text('输入-当前布局', '手柄'):
                self._gamepad_confirmed = True
                return self._send_action('返回设置上一级', gamepad_key='east')
            if self._has_text('输入-当前布局', '触屏'):
                if self._has_text('输入-布局选项', '手柄'):
                    return self._send_action(
                        '选择手柄布局', area_name='输入-布局选项', target='手柄',
                    )
                if self._has_text('输入-布局选项', '触屏'):
                    return self.round_fail('UI 布局没有手柄选项，请检查手柄是否被游戏识别')
                return self._send_action(
                    '展开UI布局', area_name='输入-当前布局', target='触屏',
                )

        if self._has_text('设置-侧栏', '声音/触觉'):
            if (
                self._gamepad_confirmed or self._has_text('手柄-返回提示', 'B')
                or self._has_text('登录-返回提示', 'B')
                or self._has_text('设置-侧栏', '手柄按键')
            ):
                self._gamepad_confirmed = True
                return self._send_action('返回设置上一级', gamepad_key='east')
            return self._send_action('打开输入设置', area_name='设置-输入', target='输入')

        if self._has_text('菜单-底部', '仓库') and self._has_text('菜单-底部', '更多'):
            if self._gamepad_confirmed or self._has_text('手柄-返回提示', 'B'):
                self._gamepad_confirmed = True
                return self._send_action('返回大世界', gamepad_key='east')
            return self._send_action('打开触屏设置', area_name='菜单-设置')

        from zzz_od.operation.gamepad.predefined_team_scan import is_team_management

        if not self._cold_start and is_team_management(self.ctx, self.last_screenshot):
            return self._send_action('退出编队管理', gamepad_key='east')
        return self._wait_for_known_screen()

    def _prepare_interrupted_challenge(self) -> OperationRoundResult | None:
        """与原登录流程一致取消未完成挑战，先核对提示、选项和实际焦点。"""
        if not self._has_text('登录后-未完成挑战说明', '当前正在处理'):
            return None
        resume_lost_void = getattr(self.ctx, 'macos_resume_lost_void', False)
        if resume_lost_void and not self._has_text('登录后-未完成挑战说明', '战线肃清'):
            return self.round_fail('未完成挑战不是已授权的战线肃清，未发送输入')
        buttons = '登录后-未完成挑战按钮'
        cancel = self._text_rect(buttons, '取消')
        confirm = self._text_rect(buttons, '确认')
        if (cancel is None or confirm is None or not self._has_text(buttons, '选择')
                or not self._area_found('登录后-未完成挑战选择')):
            return None
        if resume_lost_void:
            if has_filled_highlight(self.last_screenshot, confirm, 'yellow'):
                self.save_screenshot(prefix='macos_lost_void_resume_prompt')
                return self._send_action('继续战线肃清', gamepad_key='south')
            if not has_filled_highlight(self.last_screenshot, cancel, 'yellow'):
                return self.round_fail('未完成挑战选项焦点不明确，已停止')
            return self._send_action('选择继续战线肃清', gamepad_key='dpad_right')
        if has_filled_highlight(self.last_screenshot, cancel, 'yellow'):
            self.save_screenshot(prefix='macos_interrupted_challenge_cancel')
            return self._send_action('取消未完成挑战', gamepad_key='south')
        if not has_filled_highlight(self.last_screenshot, confirm, 'yellow'):
            return self.round_fail('未完成挑战选项焦点不明确，已停止')
        return self._send_action('选择取消未完成挑战', gamepad_key='dpad_left')

    def _prepare_login_event(self) -> OperationRoundResult | None:
        """按登录活动类型领取或返回，每个动作只在对应画面发送一次。"""
        if (self._has_text('登录后-活动说明', '提前解锁最新剧情')
                and self._has_text('登录后-活动卡片', '提前解锁')
                and self._has_text('登录后-活动按键', 'B')
                and self._has_text('登录后-活动按键', '返回')):
            return self._send_action('关闭主线提前解锁提示', gamepad_key='east')
        # 惊喜派送中是独立七日签到页，仅返回，不代领未交办的菲林。
        if (self._has_text('登录后-活动说明', '惊喜派送中')
                and self._has_text('登录后-活动说明', '剩余')
                and all(self._has_text('登录后-活动卡片', word) for word in ('DAYS', '07'))
                and (self._has_text('登录后-活动卡片', '未解锁')
                     or self._has_text('登录后-活动卡片', '已领取'))
                and self._has_text('登录后-活动按键', 'B')
                and self._has_text('登录后-活动按键', '返回')):
            return self._send_action('关闭惊喜派送中签到活动', gamepad_key='east')
        # 星途赴约独立签到弹页只返回，不代领未交办的活动奖励。
        if (self._has_text('登录后-活动说明', '星途赴约')
                and self._has_text('登录后-活动说明', '剩余')
                and (self._has_text('登录后-活动卡片', '未解锁')
                     or all(self._has_text('登录后-活动卡片', word)
                            for word in ('DAYS', '07', 'REWARD', '已领取')))
                and self._has_text('登录后-活动按键', 'B')
                and self._has_text('登录后-活动按键', '返回')):
            return self._send_action('关闭星途赴约签到活动', gamepad_key='east')
        # 特定版本登录页只返回，不领取或进入网页活动。
        if (self._has_text('登录后-活动说明', '战于黎明之前')
                and self._has_text('登录后-活动说明', '累计签到7日')
                and self._has_text('登录后-活动说明', '菲林')
                and self._has_text('登录后-活动按键', '返回')
                and self._has_text('登录后-活动按键', 'B')):
            return self._send_action('关闭决战于黎明之前活动', gamepad_key='east')
        # 新的七日邦布券活动与旧版全新放送不同；只返回，保留奖励。
        if (self._has_text('登录后-活动说明', '累计登录7天')
                and self._has_text('登录后-活动说明', '邦布券')
                and not self._has_text('登录后-活动说明', '全新放送')
                and self._has_text('登录后-活动按键', '返回')
                and self._has_text('登录后-活动按键', 'B')):
            return self._send_action('关闭七日邦布券活动', gamepad_key='east')
        claimed = '领取版本登录奖励' in self._sent_actions
        confirmed = '确认版本登录奖励' in self._sent_actions
        if claimed and self._has_text('登录后-获得奖励', '获得'):
            rect = self._text_rect('登录后-获得奖励', '确认')
            if rect is not None and self._has_text('登录后-获得奖励', '选择') \
                    and has_filled_highlight(self.last_screenshot, rect, 'yellow'):
                return self._send_action('确认版本登录奖励', gamepad_key='south')
            return self.round_wait('等待版本奖励确认按钮', wait=0.4)
        if (
            self._has_text('登录后-活动说明', '全新放送')
            and self._has_text('登录后-活动说明', '累计登录7天')
            and self._has_text('登录后-活动按键', '返回')
            and self._has_text('登录后-活动按键', 'B')
        ):
            if confirmed:
                return self._send_action('关闭登录后全新放送', gamepad_key='east')
            if claimed:
                return self._wait_after_action('领取版本登录奖励')
            area = self.ctx.screen_loader.get_area(self.SCREEN_NAME, '登录后-活动卡片')
            image = self.last_screenshot[area.y1:area.y2, area.x1:area.x2]
            for text, matches in self._read_area('登录后-活动卡片').items():
                if text.replace(' ', '').startswith('领取') and matches.max is not None \
                        and has_filled_highlight(image, matches.max.rect, 'yellow'):
                    self.save_screenshot(prefix='macos_login_event_before')
                    return self._send_action('领取版本登录奖励', gamepad_key='south')
            return self.round_fail('全新放送未识别到可领取焦点，未跳过奖励')
        return None

    def _login_gamepad_hint_visible(self) -> bool:
        """复用旧图标，并兼容当前窗口尺寸下的登录图标。"""
        if self._area_found('登录-手柄进入提示'):
            return True
        matcher = getattr(self.ctx, 'tm', None)
        area = self.ctx.screen_loader.get_area(self.SCREEN_NAME, '登录-手柄进入提示')
        if matcher is None or area is None:
            return False
        matches = matcher.crop_and_match_template(
            self.last_screenshot, area.rect, 'ios_gamepad',
            'bootstrap_login_gamepad_enter_1132', threshold=0.9,
        )
        return matches.max is not None

    def _prepare_login(self) -> OperationRoundResult | None:
        """只处理已建档的登录就绪页，成对凭据提示出现时停止。"""
        credential_pairs = (
            ('输入手机号注册/登录', '验证码'),
            ('忘记密码', '手机号'),
            ('忘记密码', '邮箱'),
            ('扫码登录', '保留登录记录'),
            ('请在手机上点击', '确认登录'),
            ('登录其他账号', '进入游戏'),
            ('用户协议', '隐私政策'),
        )
        if any(
            self._has_text('登录-凭据提示', first)
            and self._has_text('登录-凭据提示', second)
            for first, second in credential_pairs
        ):
            return self.round_fail('需要完成账号登录或验证，请在游戏中完成后重新准备')

        if (
            self._login_gamepad_hint_visible()
            and self._has_text('登录-手柄主提示', '进入游戏')
        ):
            self._gamepad_confirmed = True
            if '进入已保存账号' in self._sent_actions:
                return self._wait_for_login()
            self._login_wait_until = time.time() + 60
            self.timeout_seconds = 155 if self._cold_start else 95
            return self._send_action('进入已保存账号', gamepad_key='south')

        if (
            self._has_text('登录-触屏主提示', '点击进入游戏')
            and self._area_found('登录-触屏设置')
        ):
            return self._send_action('打开登录设置', area_name='登录-触屏设置')
        return None

    def _wait_for_login(self) -> OperationRoundResult:
        """进入一次后最多等六十秒，不重复 A 或用鼠标尝试推进。"""
        if self._login_wait_until is None or time.time() >= self._login_wait_until:
            return self._failure_with_evidence('进入账号后等待', '进入游戏后等待60秒仍未确认手柄大世界')
        return self.round_wait('等待登录与场景加载，未重复输入', wait=0.5)

    def _wait_for_known_screen(self) -> OperationRoundResult:
        """新启动最多等六十秒，热会话仍按八帧未知画面停止。"""
        if self._login_wait_until is not None:
            return self._wait_for_login()
        if self._startup_wait_until is not None:
            if time.time() >= self._startup_wait_until:
                return self._failure_with_evidence('冷启动识别', '冷启动等待60秒仍未识别到可继续的登录或游戏画面')
            return self.round_wait('等待冷启动登录画面，未发送输入', wait=0.5)
        self._unknown_frames += 1
        if self._unknown_frames >= 8:
            return self._failure_with_evidence('启动识别', '未识别到已支持的 Mac 启动画面，已停止且未猜测点击')
        return self.round_wait('等待已建档的 Mac 启动画面', wait=0.4)
