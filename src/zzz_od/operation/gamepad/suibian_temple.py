"""随便观的手柄入口，保留原应用和配置。"""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

import cv2

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from zzz_od.operation.gamepad.focus import highlight_mask
from zzz_od.operation.gamepad.rewards import _GamepadRewardOperation
from zzz_od.operation.gamepad.transport import GamepadTransport

if TYPE_CHECKING:
    from one_dragon.base.operation.operation_round_result import OperationRoundResult
    from zzz_od.application.suibian_temple.suibian_temple_config import (
        SuibianTempleConfig,
    )
    from zzz_od.context.zzz_context import ZContext


def validate_macos_temple_config(config: SuibianTempleConfig) -> str | None:
    """不静默跳过用户启用的手动经营或购买配置。"""
    if not config.auto_manage_enabled:
        return 'Mac 随便观手动游历、饮茶仙、制造与售卖尚未适配；原配置保留'
    if config.good_goods_purchase_enabled or config.boo_box_purchase_enabled:
        return 'Mac 随便观好物铺与邦巢购买尚未适配；未修改原购买开关'
    return None


class GamepadTempleTransport(GamepadTransport):
    """地图传送沿现有导航，落点确认使用经营页而非大世界。"""

    SUPPORTED_TARGETS: ClassVar[set[tuple[str, str]]] = {('澄辉坪', '随便观')}

    def __init__(self, ctx: ZContext) -> None:
        super().__init__(ctx, '澄辉坪', '随便观')
        self.timeout_seconds = 140

    @node_from(from_name='确认手柄地图传送')
    @operation_node(name='等待手柄传送落地', node_max_retry_times=30, timeout_seconds=40)
    def wait_for_world(self) -> OperationRoundResult:
        """只确认已有入口/托管标题，陌生落点保存现场。"""
        area = self.ctx.screen_loader.get_area('随便观-入口', '手柄-页面文字')
        if self.last_screenshot is None or area is None:
            return self.round_retry('等待随便观画面', wait=1)
        words = self.ctx.ocr.run_ocr(self.last_screenshot)
        text = ''.join(words).replace(' ', '')
        if ('经营日志' in text and '自动托管' in text) or ('邻里街坊' in text and any(word in text for word in ('托管中', '经营方针', '派驻邦布'))):
            self.save_screenshot(prefix='macos_temple_entry')
            return self.round_success('随便观入口已打开')
        if self.node_retry_times >= 15:
            path = self.save_screenshot(prefix='macos_temple_entry_pending')
            return self.round_fail('随便观手柄落点待建档', data={'screenshot': path})
        return self.round_retry('等待随便观落地或入口稳定', wait=1)


class GamepadTempleAutoManage(_GamepadRewardOperation):
    """领取已完成托管收益并重新开始，进行中的托管保留。"""

    def __init__(self, ctx: ZContext, restart: bool = True) -> None:
        self.restart: bool = restart
        self._closed: bool = False
        self._panel_sent: bool = False
        super().__init__(ctx, op_name='手柄随便观自动托管', timeout_seconds=150)
        self._claim_sent: bool = False
        self._start_sent: bool = False
        self._confirm_signature: tuple[str, ...] | None = None
        self._unknown: int = 0
        self.claimed: bool = False
        self._last_input_frame: float = -1

    @operation_node(name='领取并继续托管', is_start_node=True, node_max_retry_times=12)
    def manage(self) -> OperationRoundResult:
        """只在已识别的本业务状态输入，预计收益不能当作已成熟收益。"""
        if self.last_screenshot is None:
            return self.round_retry('等待托管截图', wait=1)
        words = self.ctx.ocr.run_ocr(self.last_screenshot)
        text = ''.join(words).replace(' ', '')
        if self.last_screenshot_time <= self._last_input_frame:
            return self.round_wait('等待操作后的新帧', wait=0.5)
        reward = '获得奖励' in text and '确认' in text and any(name in text for name in ('云纹徽', '百通宝'))
        paused_production = '已暂停正在运作的制造台和游历小队' in text and '确认' in text
        if reward or paused_production:
            if not (self._claim_sent or self._start_sent):
                return self._pending_evidence('temple_unrelated_reward', '已有奖励页未确认来源为本次托管操作')
            signature = tuple(sorted(word for word, matches in words.items()
                                     if any(500 <= item.center.x <= 1450 and 350 <= item.center.y <= 800 for item in matches)))
            if self._confirm_signature != signature:
                self._save_evidence('temple_reward' if reward else 'temple_start_confirmation')
                self.ctx.controller.btn_tap('south')
                self._confirm_signature = signature
                self._last_input_frame = self.last_screenshot_time
                if reward:
                    self.claimed = True
            return self.round_wait('等待托管确认后返回', wait=1)
        panel = '经营日志' in text and '自动托管' in text
        if '邻里街坊' in text and '自动托管中' in text and '可关闭自动托管进行手动操作' in text:
            self._save_evidence('temple_in_progress')
            return self.round_success('托管进行中，保留至完成后领取', data={'claimed': False, 'pending_completion': True})
        if not self.restart and '邻里街坊' in text and '游历' in text and '经营' in text and not panel:
            return self.round_success('未开启自动托管', data={'claimed': self.claimed})
        if not panel and self.restart and {'经营方针', '派驻邦布', '经营', '游历', '邻里街坊'} <= words.keys():
            if not self._panel_sent:
                self.ctx.controller.btn_tap('west')
                self._panel_sent = True
                self._last_input_frame = self.last_screenshot_time
            return self.round_retry('等待经营日志', wait=1)
        if panel:
            self._confirm_signature = None
            self._unknown = 0
            if self._start_sent and any(name in text for name in ('停止托管', '自动托管中')) and '领取收益' not in text:
                self._save_evidence('temple_running')
                return self.round_success('托管已继续', data={'claimed': self.claimed, 'evidence_paths': self.evidence_paths})
            if '领取收益' in text and '自动托管已完成' in text:
                if not self._claim_sent:
                    if not self._save_evidence('temple_before_claim'):
                        return self.round_fail('领取前证据保存失败')
                    self.ctx.controller.btn_tap('west')
                    self._claim_sent = True
                    self._last_input_frame = self.last_screenshot_time
                return self.round_wait('等待已完成托管结算', wait=1)
            if '开始托管' in text:
                if not self.restart:
                    if not self._closed:
                        self.ctx.controller.btn_tap('east')
                        self._last_input_frame = self.last_screenshot_time
                        self._closed = True
                    return self.round_retry('等待随便观手动经营入口', wait=1)
                if not self._start_sent:
                    self._save_evidence('temple_before_start')
                    self.ctx.controller.btn_tap('west')
                    self._start_sent = True
                    self._last_input_frame = self.last_screenshot_time
                return self.round_wait('等待开始托管', wait=1)
            if '停止托管' in text and not self._start_sent:
                self._save_evidence('temple_in_progress')
                return self.round_success('托管进行中，保留至完成后领取', data={'claimed': False, 'pending_completion': True})
        self._unknown += 1
        if self._unknown <= 4:
            return self.round_retry('等待托管页面动画或奖励稳定', wait=1)
        return self._pending_evidence('temple_unknown', '托管交互画面待建档，未猜测确认')


class GamepadTempleBackToWorld(_GamepadRewardOperation):
    """从已知托管页和入口退回大世界。"""

    def __init__(self, ctx: ZContext) -> None:
        super().__init__(ctx, op_name='手柄退出随便观', timeout_seconds=30)
        self._count: int = 0
        self._last_frame: float = -1

    @operation_node(name='返回大世界', is_start_node=True, node_max_retry_times=10)
    def back(self) -> OperationRoundResult:
        if self.last_screenshot is None or self.last_screenshot_time <= self._last_frame:
            return self.round_retry('等待返回新帧', wait=1)
        if self.round_by_find_area(self.last_screenshot, '大世界-普通', '快捷手册').is_success:
            return self.round_success('随便观已返回大世界')
        words = ''.join(self.ctx.ocr.run_ocr(self.last_screenshot)).replace(' ', '')
        known = ('经营日志' in words and '自动托管' in words) or ('邻里街坊' in words and any(name in words for name in ('托管中','经营方针','派驻邦布')))
        if not known and self._count > 0 and self.node_retry_times < 6:
            return self.round_retry('等待退出随便观加载结束', wait=1)
        if not known or self._count >= 4:
            return self._pending_evidence('temple_unknown_return', '未识别随便观返回页面')
        self.ctx.controller.btn_tap('east')
        self._count += 1
        self._last_frame = self.last_screenshot_time
        return self.round_retry('等待退出随便观', wait=1)


class GamepadTempleNeighborhood(_GamepadRewardOperation):
    """从随便观入口打开邻里街坊，确认四个入口后才允许继续。"""

    DESTINATIONS: ClassVar[tuple[str, ...]] = ('饮茶仙', '好物铺', '邦巢')

    def __init__(self, ctx: ZContext, target: str) -> None:
        self.target: str = target
        self._last_focus: str | None = None
        self._entered: bool = False
        super().__init__(ctx, op_name='手柄随便观邻里街坊', timeout_seconds=25)
        self._sent: bool = False

    def handle_init(self) -> None:
        self._last_focus = None
        self._entered = False
        self._sent = False

    @operation_node(name='打开邻里街坊', is_start_node=True, node_max_retry_times=12)
    def open_menu(self) -> OperationRoundResult:
        if self.last_screenshot is None:
            return self.round_retry('等待随便观截图', wait=0.8)
        words = self.ctx.ocr.run_ocr(self.last_screenshot)
        text = ''.join(words).replace(' ', '')
        if self.target not in self.DESTINATIONS:
            return self.round_fail('未知的邻里街坊目标')
        if self._entered:
            labels = {'好物铺': ('经营购置', '邦布能源插件'), '邦巢': ('刷新', '聘用'), '饮茶仙': ('邻里心愿', '定期采办')}
            if all(label in text for label in labels[self.target]):
                return self.round_success(f'已进入{self.target}')
            return self.round_retry(f'等待{self.target}详情', wait=1)
        names = ('饮茶仙', '好物铺', '德丰大押', '邦巢')
        if all(name in words for name in names) and '选择' in text and '返回' in text and ('A' in words or 'A选择' in text):
            focused: list[str] = []
            for name in names:
                labels = [m.center for m in words[name] if 640 < m.center.y < 725]
                if len(labels) != 1:
                    return self.round_retry('等待唯一店铺名称', wait=0.8)
                point = labels[0]
                if point.y < 380 or point.x < 70:
                    continue
                icon = self.last_screenshot[point.y - 380:point.y - 320, point.x - 70:point.x + 70]
                contours, _ = cv2.findContours(highlight_mask(icon, 'yellow'), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                for contour in contours:
                    x, _, w, h = cv2.boundingRect(contour)
                    if 28 <= w <= 45 and 16 <= h <= 31 and abs(x + w / 2 - 70) < 18 and cv2.contourArea(contour) > 300:
                        focused.append(name)
            if len(focused) != 1 or focused[0] == self._last_focus:
                return self.round_retry('等待唯一店铺箭头', wait=0.8)
            self._last_focus = focused[0]
            if focused[0] == self.target:
                self._entered = True
                self.ctx.controller.btn_tap('south')
            else:
                self.ctx.controller.btn_tap('dpad_right' if names.index(self.target) > names.index(focused[0]) else 'dpad_left')
            return self.round_retry('等待店铺焦点或详情更新', wait=1)
        if not self._sent and '派驻邦布' in text and '邻里街坊' in words:
            label = words['邻里街坊'].max
            if label is not None:
                x, y = label.x, label.center.y
                prompt = self.last_screenshot[max(0, y - 36):y + 36, max(0, x - 120):x]
                if prompt.size and self.ctx.tm.match_template(
                    prompt, 'ios_gamepad', 'temple_neighborhood_start', threshold=0.85,
                ).max is not None:
                    self._sent = True
                    self.ctx.controller.btn_tap('start')
        return self.round_retry('等待邻里街坊菜单及手柄提示', wait=1)


class GamepadTempleCloseShop(_GamepadRewardOperation):
    """只从已识别的经营、游历和邻里页面按 B 返回，绝不确认交易。"""

    def __init__(self, ctx: ZContext) -> None:
        super().__init__(ctx, op_name='手柄返回随便观入口', timeout_seconds=25)
        self._closed: set[str] = set()

    def handle_init(self) -> None:
        self._closed.clear()

    @operation_node(name='退出随便观子页面', is_start_node=True, node_max_retry_times=10)
    def back(self) -> OperationRoundResult:
        if self.last_screenshot is None:
            return self.round_retry('等待店铺画面', wait=0.8)
        text = ''.join(self.ctx.ocr.run_ocr(self.last_screenshot)).replace(' ', '')
        if any(label in text for label in ('兑换确认', '确认购买', '无法聘用')):
            return self.round_fail('当前有未处理的交易提示')
        if all(label in text for label in ('派驻邦布', '邻里街坊')):
            return self.round_success('已返回随便观入口')
        for page, labels in (
            ('经营总览', ('开物清单', '制造台', '货架')),
            ('制造坊', ('制造坊', '自动收货中', '售卖')),
            ('售卖铺', ('售卖铺', '邦掌柜', '制造')),
            ('游历详情', ('探索进程', '物资', '游历小队')),
            ('游历地图', ('游历小队', '旧址')),
            ('好物铺', ('经营购置', '采集兑换', '返回')),
            ('邦巢', ('刷新', '聘用', '返回')),
            ('饮茶仙', ('邻里心愿', '定期采办', '返回')),
            ('邻里街坊', ('好物铺', '饮茶仙', '邦巢', '德丰大押', '返回')),
        ):
            if all(label in text for label in labels):
                if page not in self._closed:
                    self.ctx.controller.btn_tap('east')
                    self._closed.add(page)
                return self.round_retry(f'等待退出{page}', wait=1)
        return self.round_retry('等待明确的店铺或随便观入口', wait=1)


class GamepadTempleOpenSection(_GamepadRewardOperation):
    """核对入口卷轴上方唯一箭头，进入经营或游历。"""

    def __init__(self, ctx: ZContext, target: str) -> None:
        super().__init__(ctx, op_name=f'手柄随便观{target}', timeout_seconds=30)
        self.target: str = target
        self._entered: bool = False
        self._moved: bool = False

    def handle_init(self) -> None:
        self._entered = False
        self._moved = False

    @operation_node(name='选择经营或游历', is_start_node=True, node_max_retry_times=8)
    def select(self) -> OperationRoundResult:
        if self.target not in ('经营', '游历'):
            return self.round_fail('未支持的经营入口')
        if self.last_screenshot is None:
            return self.round_retry('等待入口截图', wait=1)
        words = self.ctx.ocr.run_ocr(self.last_screenshot)
        text = ''.join(words).replace(' ', '')
        if self._entered:
            if self.target == '游历' and '游历小队' in text:
                return self.round_success('已进入游历')
            if self.target == '经营' and '制造' in text and '售卖' in text and '邻里街坊' not in text:
                return self.round_success('已进入经营')
            return self.round_retry('等待目标页面', wait=1)
        if not {'经营方针', '邻里街坊', '经营', '游历', '选择'} <= words.keys():
            return self.round_retry('等待手动经营入口', wait=1)
        focused: list[str] = []
        for name in ('经营', '游历'):
            if len(words[name]) != 1:
                return self.round_retry('等待卷轴标题', wait=1)
            point = words[name].max.center
            if point.y < 130 or point.x < 60:
                continue
            icon = self.last_screenshot[point.y - 130:point.y - 73, point.x - 55:point.x + 55]
            contours, _ = cv2.findContours(highlight_mask(icon, 'yellow'), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            if any(27 <= cv2.boundingRect(c)[2] <= 44 and 15 <= cv2.boundingRect(c)[3] <= 32
                   and cv2.contourArea(c) > 300 for c in contours):
                focused.append(name)
        if focused == [self.target]:
            self.ctx.controller.btn_tap('south')
            self._entered = True
        elif len(focused) == 1 and not self._moved:
            self.ctx.controller.btn_tap('dpad_right' if self.target == '游历' else 'dpad_left')
            self._moved = True
        return self.round_retry('等待卷轴焦点或页面更新', wait=1)


class GamepadTempleAdventureTarget(_GamepadRewardOperation):
    """按上游游历任务名称定位地图区域，进入后不派遣。"""

    def __init__(self, ctx: ZContext, mission: str) -> None:
        super().__init__(ctx, op_name='手柄游历目标', timeout_seconds=65)
        self.mission: str = mission
        self._sent: set[tuple[str, str]] = set()
        self._opened: bool = False

    def handle_init(self) -> None:
        self._sent.clear()
        self._opened = False

    @operation_node(name='定位游历地图', is_start_node=True, node_max_retry_times=20)
    def locate(self) -> OperationRoundResult:
        from zzz_od.application.suibian_temple.suibian_temple_config import (
            SuibianTempleAdventureMission,
        )

        if self.mission not in SuibianTempleAdventureMission.__members__:
            return self.round_fail('未识别原游历任务')
        if self.last_screenshot is None:
            return self.round_retry('等待游历画面', wait=0.8)
        words = self.ctx.ocr.run_ocr(self.last_screenshot)
        text = ''.join(words).replace(' ', '')
        if self._opened:
            if all(word in text for word in ('探索进程', '物资', '自动选择邦布', '派遣', '游历小队')):
                tabs = []
                for tier, x in enumerate((1425, 1526, 1627, 1728), 1):
                    strip = self.last_screenshot[112:181, x - 40:x + 40]
                    mask = cv2.inRange(cv2.cvtColor(strip, cv2.COLOR_RGB2HSV), (20, 135, 190), (40, 255, 255))
                    if cv2.countNonZero(mask) > 2900:
                        tabs.append(tier)
                if len(tabs) == 1:
                    wanted = int(SuibianTempleAdventureMission[self.mission].value[-1])
                    if tabs[0] == wanted:
                        return self.round_success('已进入游历目标', data=self.mission)
                    key = 'left_shoulder' if tabs[0] > wanted else 'right_shoulder'
                    if (str(tabs[0]), key) not in self._sent:
                        self._sent.add((str(tabs[0]), key))
                        self.ctx.controller.btn_tap(key)
            return self.round_retry('等待游历目标详情', wait=1)
        if '游历小队' not in text or '探索进程' in text:
            return self.round_retry('等待游历小队提示', wait=0.8)
        target = SuibianTempleAdventureMission[self.mission].value[:-2]
        names = {mission.value[:-2] for mission in SuibianTempleAdventureMission}
        points = {word.replace(' ', ''): matches.max.center for word, matches in words.items()
                  if word.replace(' ', '') in names and len(matches) == 1}
        focused = []
        for name, point in points.items():
            if point.y < 110 or point.x < 152 or point.x + 152 >= self.last_screenshot.shape[1]:
                continue
            # 地图平移时箭头会闪动，检测同一标题上方的左右圆弧和底边。
            card = self.last_screenshot[point.y - 106:point.y - 16, point.x - 152:point.x + 152]
            yellow = cv2.inRange(cv2.cvtColor(card, cv2.COLOR_RGB2HSV), (20, 110, 180), (40, 255, 255))
            if (cv2.countNonZero(yellow[:41, :20]) >= 180 and cv2.countNonZero(yellow[:41, -20:]) >= 180
                    and ((yellow[-16:, 87:217] > 0).sum(axis=1) >= 115).sum() >= 5):
                focused.append(name)
        if len(focused) != 1:
            return self.round_retry('等待游历地图唯一箭头', wait=1)
        current = focused[0]
        if target == current:
            self._opened = True
            self.ctx.controller.btn_tap('south')
            return self.round_retry('等待所选游历区域', wait=1)
        if target in points:
            dx = points[target].x - points[current].x
            dy = points[target].y - points[current].y
            key = ('dpad_right' if dx > 0 else 'dpad_left') if abs(dx) > abs(dy) else (
                'dpad_down' if dy > 0 else 'dpad_up'
            )
        else:
            key = 'dpad_right' if target.startswith('科研院旧址') else 'dpad_left'
        if (current, key) in self._sent:
            return self.round_retry('等待游历地图移动', wait=1)
        self._sent.add((current, key))
        self.ctx.controller.btn_tap(key)
        return self.round_retry('等待游历区域焦点更新', wait=1)


class GamepadTempleBusiness(_GamepadRewardOperation):
    """按经营总览下方的选择提示定位制造台和货架。"""

    def __init__(self, ctx: ZContext, target: str) -> None:
        super().__init__(ctx, op_name='手柄随便观经营分区', timeout_seconds=30)
        self.target: str = target
        self._seen: set[str] = set()

    def handle_init(self) -> None:
        self._seen.clear()

    @operation_node(name='选择经营分区', is_start_node=True, node_max_retry_times=9)
    def select(self) -> OperationRoundResult:
        names = ('开物', '制造', '售卖')
        if self.target not in names[1:]:
            return self.round_fail('未支持的经营分区')
        if self.last_screenshot is None:
            return self.round_retry('等待经营画面', wait=1)
        words = self.ctx.ocr.run_ocr(self.last_screenshot)
        if self.target in self._seen:
            text = ''.join(words).replace(' ', '')
            if '开物清单' not in text and ('制造坊' if self.target == '制造' else '售卖铺') in text:
                return self.round_success(f'已进入{self.target}')
            return self.round_retry('等待分区详情', wait=1)
        if self.target == '售卖' and {'制造坊', '售卖', 'RB', '自动收货中'} <= words.keys():
            self._seen.add(self.target)
            self.ctx.controller.btn_tap('right_shoulder')
            return self.round_retry('等待售卖铺', wait=1)
        if not {*names, '开物清单', '制造台', '货架', '选择'} <= words.keys() or len(words['选择']) != 1:
            return self.round_retry('等待经营总览', wait=1)
        hint = words['选择'].max.center
        selected = [n for n in names if len(words[n]) == 1 and abs(words[n].max.center.x - hint.x) < 95
                    and 870 <= hint.y <= 960]
        if len(selected) != 1 or selected[0] in self._seen:
            return self.round_retry('等待选择提示移动', wait=1)
        current = selected[0]
        self._seen.add(current)
        if current == self.target:
            self.ctx.controller.btn_tap('south')
        else:
            self.ctx.controller.btn_tap('dpad_right' if names.index(current) < names.index(self.target) else 'dpad_left')
        return self.round_retry('等待经营分区焦点更新', wait=1)
