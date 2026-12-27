"""读取模拟室和区域巡防多倍活动，生成仅本次运行使用的原格式计划。"""

from __future__ import annotations

import re
import uuid
from dataclasses import replace
from typing import TYPE_CHECKING

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from zzz_od.operation.gamepad.agent_training import (
    GamepadCloseTrainingHandbook,
    GamepadOpenTrainingTarget,
)
from zzz_od.operation.gamepad.gamepad_operation import GamepadOperation

if TYPE_CHECKING:
    from one_dragon.base.matcher.match_result import MatchResultList
    from one_dragon.base.operation.operation_round_result import OperationRoundResult
    from zzz_od.application.charge_plan.charge_plan_config import ChargePlanItem
    from zzz_od.context.zzz_context import ZContext


def read_double_reward_count(words: dict[str, MatchResultList], category: str = '实战模拟室') -> int:
    """次数必须属于当前分类多倍提示同一行，不能误用资源栏或其他进度数字。"""
    event_words = [
        text for text in words if re.search(r'[双二三]倍', ''.join(text.split())) is not None
    ]
    patrol = category == '区域巡防'
    labels = [(text, match) for text in event_words for match in words[text]
              if (('怪物卡' not in text and 450 < match.center.x < 1700 and 200 < match.center.y < 410)
                  if patrol else '怪物卡' in ''.join(text.split()))]
    if not labels:
        if event_words:
            raise ValueError('多倍提示格式尚未确认')
        return 0
    counts: set[int] = set()
    for label, anchor in labels:
        for text, matches in words.items():
            compact = text.replace(' ', '').replace('／', '/')
            pattern = r'(?<!\d)([0-2])/2(?!\d)' if patrol else r'(?<!\d)([0-5])/5(?!\d)'
            count = re.search(pattern, compact)
            if count is None:
                continue
            if text == label or any(abs(match.center.y - anchor.center.y) < 35
                                    and -30 < match.center.x - anchor.right_bottom.x < 350 for match in matches):
                counts.add(int(count[1]))
    if len(counts) != 1:
        raise ValueError('多倍剩余次数无法唯一确认')
    return counts.pop()


def make_double_reward_plan(source: ChargePlanItem, remaining: int, current_charge: int) -> ChargePlanItem | None:
    """沿用原双倍配置，按可用电量取最多五卡，临时ID与计数不写回配置。"""
    if not 0 <= remaining <= 5 or current_charge < 0:
        raise ValueError('双倍次数或当前电量无效')
    if source.category_name != '实战模拟室' or source.is_agent_plan:
        raise ValueError('双倍临时计划只支持普通模拟室材料')
    cards = min(remaining, current_charge // 20)
    if cards == 0:
        return None
    return replace(source, card_num=str(cards), run_times=0, plan_times=1,
                   skipped=False, plan_id=str(uuid.uuid4()))


def make_patrol_reward_plan(source: ChargePlanItem, remaining: int, current_charge: int) -> ChargePlanItem | None:
    """区域巡防按场数计算，每场六十电量，不以活动倍率调整消耗。"""
    if source.category_name != '区域巡防' or source.is_agent_plan:
        raise ValueError('请选择区域巡防多倍活动副本')
    if not 0 <= remaining <= 2 or current_charge < 0:
        raise ValueError('巡防多倍次数或当前电量无效')
    runs = min(remaining, current_charge // 60)
    if runs == 0:
        return None
    return replace(source, run_times=0, plan_times=runs, skipped=False, skip_reason='', plan_id=str(uuid.uuid4()))


class GamepadCheckDoubleReward(GamepadOperation):
    """读取活动后返回大世界，不编辑原计划、不消耗电量。"""

    def __init__(self, ctx: ZContext, category: str = '实战模拟室') -> None:
        super().__init__(ctx, op_name=f'手柄检查{category}多倍活动', timeout_seconds=110)
        self.category: str = category
        self._remaining: int = 0
        self._charge: int | None = None
        self._sample: tuple[int, int | None] | None = None
        self._sample_time: float = -1

    def handle_init(self) -> None:
        self._remaining = 0
        self._charge = None
        self._sample = None
        self._sample_time = -1

    @operation_node(name='打开双倍活动分类', is_start_node=True, screenshot_before_round=False)
    def open_category(self) -> OperationRoundResult:
        return self.round_by_op_result(GamepadOpenTrainingTarget(self.ctx, self.category).execute())

    @node_from(from_name='打开双倍活动分类')
    @operation_node(name='读取双倍剩余次数', node_max_retry_times=5)
    def inspect(self) -> OperationRoundResult:
        """要求分类列表加载完整；无活动需连续两帧确认。"""
        if self.last_screenshot is None:
            return self.round_retry('等待活动截图', wait=0.8)
        words = self.ctx.ocr.run_ocr(self.last_screenshot)
        compact = {text.replace(' ', '') for text in words}
        if self.category == '区域巡防':
            from zzz_od.operation.gamepad.charge_transport import charge_mission_names

            if '驱动盘' not in compact or len(compact.intersection(charge_mission_names('区域巡防'))) < 2:
                return self.round_retry('等待巡防列表加载', wait=0.8)
        elif not {'基础材料', '代理人晋升'} <= compact:
            return self.round_retry('等待模拟室列表加载', wait=0.8)
        try:
            self._remaining = read_double_reward_count(words, self.category)
        except ValueError as error:
            return self.round_retry(str(error), wait=0.8)
        self._charge = None
        if self._remaining > 0:
            charges = {int(match[1]) for text in compact if (match := re.fullmatch(r'(\d{1,4})/240', text))}
            if len(charges) != 1:
                return self.round_retry('未确认多倍活动所需当前电量', wait=0.8)
            self._charge = charges.pop()
        sample = self._remaining, self._charge
        if self._sample != sample or self.last_screenshot_time <= self._sample_time:
            self._sample = sample
            self._sample_time = self.last_screenshot_time
            return self.round_retry('等待新帧复核多倍次数及电量', wait=0.8)
        self.save_screenshot(prefix='macos_double_reward_check')
        return self.round_success()

    @node_from(from_name='读取双倍剩余次数')
    @operation_node(name='退出活动手册', screenshot_before_round=False)
    def close(self) -> OperationRoundResult:
        result = GamepadCloseTrainingHandbook(self.ctx).execute()
        if not result.success:
            return self.round_by_op_result(result)
        return self.round_success(f'{self.category}多倍活动检查完成', data={
            'remaining': self._remaining, 'current_charge': self._charge,
        })
