"""矩阵行动的手柄专属主战和协战编队。"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, ClassVar

import cv2

from one_dragon.base.operation.operation_node import operation_node
from zzz_od.operation.gamepad.focus import (
    has_filled_highlight,
    highlight_mask,
    text_inside_frame,
)
from zzz_od.operation.gamepad.gamepad_operation import GamepadOperation
from zzz_od.operation.gamepad.transport import find_yellow_focus_frames
from zzz_od.operation.gamepad.transport_by_compendium import (
    GamepadTransportByCompendium,
)

if TYPE_CHECKING:
    from one_dragon.base.operation.operation_round_result import OperationRoundResult
    from zzz_od.context.zzz_context import ZContext


class GamepadMatrixPreset(GamepadOperation):
    """只在选中的预备队名称与原配置一致时按 A。"""

    SCREEN: ClassVar[str] = '迷失之地-矩阵行动-编队选择'

    def __init__(self, ctx: ZContext) -> None:
        super().__init__(ctx, op_name='手柄矩阵主战编队', timeout_seconds=100)
        self.nav: GamepadTransportByCompendium = GamepadTransportByCompendium(ctx, '作战', '周期征讨')
        self._sent: set[str] = set()

    def handle_init(self) -> None:
        self._sent.clear()

    def _tap(self, state: str, key: str) -> OperationRoundResult:
        if state in self._sent and self.node_retry_times > len(self._sent) + 3:
            return self.round_fail('矩阵编队焦点未按预期更新')
        if state not in self._sent:
            self.ctx.controller.btn_tap(key)
            self._sent.add(state)
        return self.round_retry('等待矩阵编队焦点更新', wait=0.85)

    @operation_node(name='选择矩阵主战预备队', is_start_node=True, node_max_retry_times=26)
    def select(self) -> OperationRoundResult:
        idx = self.ctx.lost_void.challenge_config.predefined_team_idx
        idx = 0 if idx == -1 else idx
        names = [''.join(team.name.split()) for team in self.ctx.team_config.team_list]
        if not 0 <= idx < len(names) or not names[idx] or names.count(names[idx]) != 1:
            return self.round_fail('原预备队名称为空、重复或序号无效')
        if self.last_screenshot is None or not self.check_and_update_current_screen(
            self.last_screenshot, screen_name_list=[self.SCREEN],
        ):
            return self.round_retry('等待矩阵编队界面', wait=1)
        self.nav.last_screenshot = self.last_screenshot
        tab = self.nav._read_area(self.SCREEN, '手柄-编队标签')
        teams = self.nav._read_area(self.SCREEN, '手柄-编队列表')
        if not tab or not teams:
            return self.round_fail('缺少矩阵编队区域')
        title = self.nav._text_rect(tab[1], '预备编队')
        if title is None or not has_filled_highlight(tab[0], title, 'yellow'):
            return self.round_retry('等待预备编队标签', wait=1)
        # 矩阵会记住上次编队。目标标题与同卡主战标识均匹配时不再按 A，避免取消。
        main = self.nav._read_area(self.SCREEN, '手柄-主战槽')
        titles = [match for label, matches in teams[1].items() if ''.join(label.split()) == names[idx]
                  for match in matches if 10 < match.x < 90]
        if (main and '主战' in main[1] and len(titles) == 1
                and any(150 < badge.center.y - titles[0].center.y < 210 for badge in teams[1].get('主战', ()))):
            self.ctx.lost_void.predefined_team_idx = idx
            return self.round_success('已选择配队')
        if '选择' in self._sent:
            if self.node_retry_times > len(self._sent) + 4:
                return self.round_fail('主战选择后尚未核实，未重复确认')
            return self.round_retry('等待主战代理人回执', wait=1)
        frames = find_yellow_focus_frames(teams[0], 570, 640, 230, 300, 0.55)
        if not frames:
            main = find_yellow_focus_frames(self.last_screenshot, 1070, 1130, 175, 215, 0.5)
            if len(main) == 1 and main[0].center.y < 300:
                slot = self.nav._read_area(self.SCREEN, '手柄-主战槽')
                if slot:
                    rings = [x for x in (90, 225, 360, 495)
                             if cv2.countNonZero(highlight_mask(slot[0][11:132, x-60:x+60], 'yellow')) > 850]
                    if rings == [495]:
                        return self._tap('返回第一槽', 'dpad_right')
                    if rings == [90] or '主战' in slot[1]:
                        return self._tap('列表', 'south')
            return self.round_retry('等待矩阵预备队焦点', wait=1)
        if len(frames) != 1:
            return self.round_retry('等待唯一预备队焦点', wait=1)
        frame = frames[0]
        selected = [''.join(text.split()) for text, matches in teams[1].items() for match in matches
                    if 10 < match.x < 90 and 0 < match.center.y - frame.y1 < 75 and ''.join(text.split()) in names]
        if len(selected) != 1 or names.count(selected[0]) != 1:
            return self.round_retry('等待明确的编队标题', wait=1)
        current = names.index(selected[0])
        if current == idx:
            return self._tap('选择', 'south')
        return self._tap(f'编队{current}', 'dpad_down' if current < idx else 'dpad_up')


class GamepadMatrixSupportPanel(GamepadMatrixPreset):
    """从已选择的主战编队进入协战代理人列表。"""

    def __init__(self, ctx: ZContext) -> None:
        super().__init__(ctx)
        self.op_name = '手柄矩阵协战入口'

    @operation_node(name='进入协战代理人列表', is_start_node=True, node_max_retry_times=8)
    def select(self) -> OperationRoundResult:
        if self.last_screenshot is None or not self.check_and_update_current_screen(
            self.last_screenshot, screen_name_list=[self.SCREEN],
        ):
            return self.round_retry('等待矩阵编队页', wait=1)
        self.nav.last_screenshot = self.last_screenshot
        main = self.nav._read_area(self.SCREEN, '手柄-主战槽')
        if not main or '主战' not in main[1]:
            return self.round_retry('等待主战编队确认', wait=1)
        rows = find_yellow_focus_frames(self.last_screenshot, 1070, 1130, 175, 665, 0.45)
        if len(rows) != 1:
            return self.round_retry('等待唯一主战或协战焦点', wait=1)
        if rows[0].center.y < 300:
            if find_yellow_focus_frames(self.last_screenshot, 570, 640, 235, 300, 0.55):
                return self._tap('退出列表', 'east')
            return self._tap('协战区域', 'dpad_down')
        if 300 <= rows[0].y1 <= 340:
            panel = self.nav._read_area(self.SCREEN, '手柄-协战列表')
            if panel and {'代理人', '60'} <= panel[1].keys():
                return self.round_success('已出现代理人列表')
        return self.round_retry('等待协战焦点', wait=1)


class GamepadMatrixSupport(GamepadMatrixPreset):
    """确认协战槽、UP 或首名 60 级代理人和选中后的武备。"""

    def __init__(self, ctx: ZContext) -> None:
        super().__init__(ctx)
        self.op_name = '手柄矩阵协战选择'

    @operation_node(name='选择协战代理人', is_start_node=True, node_max_retry_times=9)
    def select(self) -> OperationRoundResult:
        if self.last_screenshot is None or not self.check_and_update_current_screen(
            self.last_screenshot, screen_name_list=[self.SCREEN],
        ):
            return self.round_retry('等待矩阵编队页', wait=1)
        self.nav.last_screenshot = self.last_screenshot
        panel = self.nav._read_area(self.SCREEN, '手柄-协战列表')
        slot = self.nav._read_area(self.SCREEN, '手柄-协战槽')
        if not panel or not slot:
            return self.round_fail('未找到协战区域')
        if not {'代理人', '60'} <= panel[1].keys():
            return self.round_retry('等待协战代理人候选页', wait=1)
        targets = panel[1].get('UP') or panel[1]['60']
        first = min(targets, key=lambda m: (round(m.center.y / 100), m.center.x))
        if '协战' in slot[1]:
            # 退出后游戏会保留协战人选，须核对候选页的同卡标记，不能仅凭右槽非空推断。
            badges = panel[1].get('协战')
            if not badges or len(badges) != 1 or not (
                35 < badges.max.center.x - first.center.x < 115
                and -48 < badges.max.center.y - first.center.y < 125
            ):
                return self.round_retry('当前协战代理人与目标未匹配', wait=1)
            types = [m[1] for label in slot[1] if (m := re.match(r'[【\[]([一-龥]{2})[:：】\]]', label))]
            if len(types) != 1:
                return self.round_retry('等待协战武备属性', wait=1)
            config = self.ctx.lost_void.challenge_config
            config.clear_artifact_priority_in_battle()
            config.artifact_priority_in_battle.append(types[0])
            if find_yellow_focus_frames(panel[0], 125, 165, 165, 210, 0.45):
                return self._tap('返回协战槽', 'east')
            return self.round_success('已选择协战代理人', data=types[0])
        if '协战武备' not in slot[1]:
            return self.round_retry('等待协战候选', wait=1)
        cards = find_yellow_focus_frames(panel[0], 125, 165, 165, 210, 0.45)
        if not cards:
            icon = slot[0][4:123, 29:149]
            if cv2.countNonZero(highlight_mask(icon, 'yellow')) > 850 and any(k in slot[1] for k in ('十', '+')):
                return self._tap('协战列表', 'south')
            return self.round_retry('等待唯一的协战候选焦点', wait=1)
        if len(cards) != 1:
            return self.round_retry('等待协战代理人黄框', wait=1)
        if text_inside_frame(first.rect, cards):
            return self._tap('协战人选', 'south')
        center = cards[0].center
        if abs(first.center.y - center.y) > 105:
            key = 'dpad_up' if first.center.y < center.y else 'dpad_down'
        elif abs(first.center.x - center.x) > 80:
            key = 'dpad_left' if first.center.x < center.x else 'dpad_right'
        else:
            return self.round_retry('等待首个协战人选', wait=1)
        return self._tap(f'协战卡片{center.x // 80},{center.y // 100}', key)
