"""按枯萎之都原配置选择关卡，不复用速刷的局内路线和计数。"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from zzz_od.operation.gamepad.focus import (
    find_yellow_frames,
    has_filled_highlight,
    text_inside_frame,
)
from zzz_od.operation.gamepad.gamepad_operation import GamepadOperation
from zzz_od.operation.gamepad.hollow_eval_battle import completed_mission
from zzz_od.operation.gamepad.hollow_eval_board import (
    GamepadHollowEvalExplore,
    GamepadHollowEvalStep,
    board_moved_one_tile,
)
from zzz_od.operation.gamepad.hollow_eval_exit import GamepadHollowEvalFinish
from zzz_od.operation.gamepad.hollow_eval_speed import GamepadHollowEvalPrepare

if TYPE_CHECKING:
    from one_dragon.base.operation.operation_round_result import OperationRoundResult
    from zzz_od.context.zzz_context import ZContext
    from zzz_od.hollow_zero.hollow_map.hollow_zero_map import HollowZeroMap
    from zzz_od.hollow_zero.hollow_runner import HollowRunner


class GamepadWitheredSelect(GamepadHollowEvalPrepare):
    """按手册任务名进入难度列表并核对选中项。"""

    ZONES: ClassVar[dict[str, str]] = {
        **GamepadHollowEvalPrepare.ZONES, '巨厦遗骸': 'dpad_left', '枯败花圃': 'dpad_left',
    }

    def _zone_screen(self) -> bool:
        area = self.navigation._read_area(self.SCREEN, '手柄-枯萎区域列表')
        if not area or not self._has_labels('手柄-枯萎区域底栏', '奖励进度', '探索收集'):
            return False
        words = area[1]
        if {'旧都列车', '施工废墟', '巨厦遗骸'} <= words.keys():
            return True
        # 暂离后其他区域只显示锁。必须同时认出目标名称与该区域的唯一焦点。
        return (self.zone in words and '枯败花圃' in words and self._focused_zone() == self.zone
                and len(words.get('LOCKED', ())) >= 2 and len(words.get('未解锁', ())) >= 2)

    def __init__(self, ctx: ZContext, mission: str) -> None:
        super().__init__(ctx)
        self.op_name = '手柄枯萎之都选关'
        self.mission: str = mission
        self.resume_mission = mission
        self.zone: str = mission.partition('-')[0]
        self.names: tuple[str, ...] = tuple(
            item.mission_name for item in ctx.compendium_service.get_mission_list_data('作战', '零号空洞', self.zone)
        )

    @operation_node(name='抵达零号空洞', is_start_node=True)
    def reach(self) -> OperationRoundResult:
        if self.zone not in ('旧都列车', '施工废墟', '巨厦遗骸') or self.mission not in self.names:
            return self.round_fail('原手册未支持该枯萎之都任务')
        self.navigation.last_screenshot = self.last_screenshot
        prompt = self._resume_prompt()
        if prompt is not None:
            return self.round_success() if prompt[0] else self.round_fail('保留行动与原计划不符')
        return super().reach()

    def _selected_mission(self) -> str | None:
        area = self.navigation._read_area(self.SCREEN, '手柄-枯萎难度列表')
        if not area or not self._has_labels('手柄-施工难度底栏', '关键敌情'):
            return None
        image, words = area
        frames = find_yellow_frames(image)
        if len(frames) != 1:
            return None
        titles = [name.replace('廈', '厦').replace('·', '-').replace(' ', '') for name, matches in words.items()
                  if len(matches) == 1 and text_inside_frame(matches.max.rect, frames)]
        selected = [name for name in titles if name in self.names]
        return selected[0] if len(selected) == 1 else None

    @node_from(from_name='抵达零号空洞')
    @operation_node(name='选择枯萎之都难度', node_max_retry_times=12, timeout_seconds=60)
    def prepare(self) -> OperationRoundResult:
        self.navigation.last_screenshot = self.last_screenshot
        self.transport.last_screenshot = self.last_screenshot
        prompt = self._resume_prompt()
        if prompt is not None:
            return self.round_success('已核对保留关卡') if prompt[0] else self.round_fail('保留行动与原计划不符')
        if self._resource_prompt():
            return self.round_fail('枯萎之都资源待下载')
        current = self._selected_mission()
        if current is not None:
            if current == self.mission:
                return self.round_success('已选中枯萎之都关卡', data=current)
            key = 'dpad_up' if self.names.index(current) > self.names.index(self.mission) else 'dpad_down'
            return self._tap_once(key, f'从{current}移焦')
        if self._zone_screen():
            zone = self._focused_zone()
            if zone == self.zone:
                return self._tap_once('south', f'进入{zone}')
            if zone is not None:
                key = 'dpad_right' if zone == '资质考核' or self.zone == '巨厦遗骸' else (
                    'dpad_down' if self.zone == '旧都列车' else 'dpad_up'
                )
                if zone in ('巨厦遗骸', '枯败花圃') and self.zone != '巨厦遗骸':
                    key = 'dpad_left'
                return self._tap_once(key, f'从{zone}移焦')
        if self.transport._at_hollow_hub():
            if self._has_labels('手柄-枯萎之都入口', 'A'):
                return self._tap_once('south', '进入枯萎之都')
            if self._has_labels('手柄-迷失之地入口', 'A'):
                return self._tap_once('dpad_right', '移动到枯萎之都')
        return self.round_retry('等待枯萎之都选关画面', wait=1)


class GamepadWitheredBack(GamepadOperation):
    """从已知难度列表返回，不处理局内或放弃行动确认。"""

    def __init__(self, ctx: ZContext, mission: str, to_zones: bool = False) -> None:
        super().__init__(ctx, op_name='手柄退出枯萎之都选关', timeout_seconds=45)
        self.selector: GamepadWitheredSelect = GamepadWitheredSelect(ctx, mission)
        self.to_zones: bool = to_zones

    def handle_init(self) -> None:
        self.selector.handle_init()

    @operation_node(name='退出难度列表', is_start_node=True, node_max_retry_times=12)
    def back(self) -> OperationRoundResult:
        op = self.selector
        op.navigation.last_screenshot = op.transport.last_screenshot = op.last_screenshot = self.last_screenshot
        if self.round_by_find_area(self.last_screenshot, '大世界-普通', '快捷手册').is_success:
            return self.round_success('已返回街区')
        if op._resume_prompt() is not None or op._resource_prompt():
            return self.round_fail('当前有未处理的空洞提示')
        if op._selected_mission() is not None:
            return op._tap_once('east', '退出难度')
        if op._zone_screen():
            if self.to_zones:
                return self.round_success("已返回枯萎之都区域选择")
            return op._tap_once('east', '退出枯萎之都')
        if op.transport._at_hollow_hub():
            return op._tap_once('east', '退出零号空洞')
        return self.round_retry('等待选关返回', wait=1)


class GamepadWitheredDeploy(GamepadWitheredSelect):
    """仅从当次选中的关卡进入原阵容，保留行动不自动覆盖。"""

    def __init__(self, ctx: ZContext, mission: str) -> None:
        super().__init__(ctx, mission)
        self.op_name = '手柄枯萎之都出战'
        self.timeout_seconds = 240

    @node_from(from_name='选择枯萎之都难度', status='已核对保留关卡')
    @node_from(from_name='选择枯萎之都难度', status='已选中枯萎之都关卡')
    @operation_node(name='枯萎之都出战', node_max_retry_times=35, timeout_seconds=70)
    def deploy(self) -> OperationRoundResult:
        self.navigation.last_screenshot = self.last_screenshot
        prompt = self._resume_prompt()
        if prompt is not None:
            if not prompt[0]:
                return self.round_fail('保留行动与原计划不符')
            if not prompt[1]:
                return self.round_retry('等待保留行动确认焦点', wait=1)
            return self._tap_once('south', '续接')
        if self._resource_prompt():
            return self.round_fail('枯萎之都资源待下载')
        if '续接' in self._sent:
            if self._inside_hollow():
                return self.round_success('已续接枯萎之都', data=self.mission)
            return self.round_retry('等待保留行动局内画面', wait=1)
        if '下一步' not in self._sent:
            area = self.navigation._read_area(self.SCREEN, '手柄-施工下一步')
            if self._selected_mission() != self.mission or area is None or self.ctx.ocr.run_ocr_single_line(area[0]) != '下一步':
                return self.round_fail('出战前未重新确认原难度与下一步')
            return self._tap_once('start', '下一步')
        if '出战' not in self._sent:
            if self._is_ready():
                return self._tap_once('start', '出战')
            return self.round_retry('等待原阵容出战页', wait=1)
        if self._inside_hollow():
            return self.round_success('已进入枯萎之都', data=self.mission)
        return self.round_retry('等待枯萎之都局内标记', wait=1)


class GamepadWitheredStep(GamepadHollowEvalStep):
    """普通计划只在原额外任务退出条件成立时交付退出凭证。"""

    def __init__(self, ctx: ZContext, runner: HollowRunner | None) -> None:
        super().__init__(ctx, reuse_run=True)
        self.use_challenge_route = True
        self.runner: HollowRunner | None = runner
        self.empty_point_proof: str | None = None
        self._sampled_floor: int | None = None

    def handle_init(self) -> None:
        super().handle_init()
        self.empty_point_proof = None
        self._sampled_floor = None

    def _board_settled(self, board: HollowZeroMap) -> bool:
        """每层首次进入及暂离续接都要等待展开，不依赖正好拍到纯白格。"""
        if self.floor != self._sampled_floor:
            self._sampled_floor = self.floor
            self._expanding_since = time.monotonic()
            self._layout_to_settle = None
        return super()._board_settled(board)

    def _narrow_reward_receipt(self, cells: dict[tuple[int, int], str]) -> bool:
        """旧都列车大电视拆成四格后，按落点与其余地标核对位移。"""
        if super()._narrow_reward_receipt(cells):
            return True
        if (self.before_board is None or self.before_board.current_idx is None or self.moved_node is None
                or self.direction is None or self._before_floor != self.floor or self.floor is None
                or self._before_reward is None):
            return False
        current = self.before_board.nodes[self.before_board.current_idx].pos
        target = self.moved_node.pos
        if (not 1.6 * current.width <= target.width <= 2.4 * current.width
                or not 1.6 * current.height <= target.height <= 2.4 * current.height
                or any(cells.get(pos) in (None, '未知') for pos in ((1, 0), (0, 1), (1, 1)))):
            return False
        # 战后停在大电视左上格。用目标实际位置换算相对位移，不发送斜向或跨格输入。
        dx = round((target.x1 + target.width / 4 - current.center.x) / current.width)
        dy = round((target.y1 + target.height / 4 - current.center.y) / current.height)
        if self.direction not in ((dx, dy), (dx + 1, dy), (dx, dy + 1), (dx + 1, dy + 1)):
            return False
        after = self._reward_hud()
        # 三个新格的奖励会随机轮换，只用大电视外侧的稳定地标核实落点。
        anchors = {name for (x, y), name in cells.items() if (x not in (0, 1) or y not in (0, 1))
                   and self.before.get((x + dx, y + dy)) == name}
        return (len(anchors) >= 3 and after is not None and after[1] > self._before_reward[1]
                # 战斗事件可能降低压力。此时还须确认本步真实接战并返回。
                and (self.battle_returned or after[0] >= self._before_reward[0]
                     or (self._before_reward[0] == 90 and after[0] == 0))
                and board_moved_one_tile(self.before, cells, (dx, dy)))

    def _merit_stop(self, board: HollowZeroMap) -> OperationRoundResult | None:
        runner = self.runner
        if runner is None or self.floor not in (2, 3) or not runner.run_record.is_finished_by_weekly_times():
            return None
        # 上游默认立即写记录。手柄路径只保存本局证据，待正式结算返回后再提交。
        if (not self.empty_point_proof and self.merit_award_floor is None and self._confirmed_merit_floor is None
                and not board.contains_entry('业绩考察点')
                and any(n.entry.entry_name == '业绩考察点空' and n.confidence >= .9 for n in board.nodes)):
            self.empty_point_proof = self.save_screenshot(prefix='macos_withered_empty_point')
        if not runner._check_extra_task_finished(self.last_screenshot, board, record_empty=False):
            return None
        path = self.save_screenshot(prefix='macos_withered_extra_exit')
        if not path:
            return self.round_fail('缺少额外任务退出凭证')
        return self.round_success(self.STATUS_READY_TO_LEAVE, data={
            'floor': self.floor, 'empty_merit_tile': board.contains_entry('业绩考察点空'),
            'screenshot': path, 'mission': runner.config.mission_name, 'extra_exit': runner.config.extra_exit,
        })


class GamepadWitheredExtraExit(GamepadHollowEvalFinish):
    """按原方案核对业绩层数，不将提前退出算作通关。"""

    def __init__(self, ctx: ZContext, runner: HollowRunner, evidence: dict[str, object]) -> None:
        super().__init__(ctx, evidence)
        self.runner: HollowRunner = runner
        self.mission_title = runner.config.mission_name.replace('-', '·')
        self.op_name = '手柄结束枯萎之都额外任务'

    def _valid_stop(self, floor: int, empty_tile: bool) -> bool:
        from zzz_od.application.hollow_zero.withered_domain.withered_domain_config import (
            HollowZeroExtraExitEnum,
        )

        config = self.runner.config
        target = {
            HollowZeroExtraExitEnum.LEVEL_2_EVA.value.value: 2,
            HollowZeroExtraExitEnum.LEVEL_3_EVA.value.value: 3,
        }.get(config.extra_exit)
        return (target is not None and target <= floor <= 3 and self.runner.run_record.is_finished_by_weekly_times()
                and self.stop_evidence.get('mission') == config.mission_name
                and self.stop_evidence.get('extra_exit') == config.extra_exit)


class GamepadWitheredExplore(GamepadHollowEvalExplore):
    """使用原应用已初始化的普通挑战方案，复用棋盘、事件和自动战斗。"""

    def __init__(self, ctx: ZContext, runner: HollowRunner | None = None) -> None:
        super().__init__(ctx, continue_batches=True)
        self.op_name = '手柄枯萎之都探索'
        self.timeout_seconds = 3600
        self.step = GamepadWitheredStep(ctx, runner)

    @operation_node(name='准备施工废墟模型', is_start_node=True, screenshot_before_round=False)
    def initialize(self) -> OperationRoundResult:
        hollow = self.ctx.withered_domain
        if hollow.force_only_boss or hollow.challenge_config is None:
            return self.round_fail('普通枯萎之都挑战方案未就绪')
        return self.round_success()

    @node_from(from_name='准备施工废墟模型')
    @operation_node(name='处理事件并走格')
    def explore(self) -> OperationRoundResult:
        nav = self.step.navigation
        nav.last_screenshot = self.last_screenshot
        if self.last_screenshot is not None and (self._stalled_frames or self.ctx.withered_domain.level_info.level >= 3):
            mission = completed_mission(nav)
            if mission:
                return self.round_success('枯萎之都通关结算', data=mission)
        return super().explore()


class GamepadWitheredFinish(GamepadOperation):
    """核对当局通关和丁尼奖励并自动返回。"""

    def __init__(self, ctx: ZContext, mission: str) -> None:
        super().__init__(ctx, op_name='手柄枯萎之都通关结算', timeout_seconds=85)
        self.mission: str = mission
        self.back_op: GamepadWitheredBack = GamepadWitheredBack(ctx, mission)
        self._proof: str | None = None
        self._reward: bool | None = None
        self._limit_confirmed: bool = False
        self._sent_at: float = -1
        self._retried: bool = False

    @operation_node(name='确认普通通关', is_start_node=True, node_max_retry_times=15)
    def confirm(self) -> OperationRoundResult:
        nav = self.back_op.selector.navigation
        nav.last_screenshot = self.last_screenshot
        current = completed_mission(nav)
        if not current:
            if self._proof:
                return self.round_success()
            if not self._limit_confirmed:
                # 与暂离共用居中弹窗。该区域只包含上限说明的中段和完整确认按钮。
                modal = nav._read_area('零号空洞-事件', '手柄-速刷退出弹窗')
                if modal and any('奖励次数已到达上限，将无法继续获取常规奖励' in word for word in modal[1]):
                    button = modal[1].get('确认')
                    if button and button.max and has_filled_highlight(modal[0], button.max.rect, 'yellow'):
                        self.ctx.controller.btn_tap('south')
                        self._limit_confirmed = True
                        return self.round_retry('已确认周期奖励上限，等待通关画面', wait=1)
            return self.round_retry('等待普通通关回执', wait=1)
        if current != self.mission:
            return self.round_fail('结算副本与原计划不同')
        rewards = nav._read_area('零号空洞-入口', '手柄-速刷结算奖励')
        if not rewards or not (any(name.isdigit() for name in rewards[1])
                               or len(rewards[1].get('EMPTY', ())) == 8):
            return self.round_retry('等待奖励格数字或八个空位', wait=1)
        reward = self.round_by_find_area(self.last_screenshot, '零号空洞-战斗', '通关-丁尼奖励').is_success
        if self._proof and self._reward != reward:
            return self.round_retry('等待同一结算画面关闭', wait=1)
        if self._reward != reward:
            self._reward = reward
            return self.round_retry('复核丁尼奖励', wait=1)
        if not self._proof:
            proof = self.save_screenshot(prefix='macos_withered_complete')
            if not proof:
                return self.round_fail('通关证据未保存')
            self.ctx.controller.btn_tap('east')
            self._proof = proof
            self._sent_at = self.last_screenshot_time
        elif not self._retried and self.last_screenshot_time >= self._sent_at + 3:
            self._retried = True
            self.ctx.controller.btn_tap('east')
        return self.round_retry('等待通关页关闭', wait=1)

    @node_from(from_name='确认普通通关')
    @operation_node(name='核实通关返回街区')
    def back(self) -> OperationRoundResult:
        result = self.back_op.execute()
        if not result.success:
            return self.round_by_op_result(result)
        return self.round_success('枯萎之都通关并返回街区', data={
            'mission': self.mission, 'settlement': self._proof, 'denny': self._reward,
        })
