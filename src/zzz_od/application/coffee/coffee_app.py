import difflib
import sys
import time
import unicodedata
from typing import ClassVar

import cv2
import numpy as np

from one_dragon.base.config.config_item import get_config_item_from_enum
from one_dragon.base.geometry.point import Point
from one_dragon.base.matcher.match_result import MatchResultList
from one_dragon.base.operation.application import application_const
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_notify import NotifyTiming, node_notify
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils import cv2_utils, str_utils
from one_dragon.utils.i18_utils import gt
from zzz_od.application.charge_plan import charge_plan_const
from zzz_od.application.coffee import coffee_app_const
from zzz_od.application.coffee.coffee_config import (
    CoffeeConfig,
    CoffeeTransportPoint,
)
from zzz_od.application.zzz_application import ZApplication
from zzz_od.context.zzz_context import ZContext
from zzz_od.game_data.compendium import Coffee
from zzz_od.operation.back_to_normal_world import BackToNormalWorld
from zzz_od.operation.gamepad.coffee_menu import (
    GamepadChooseCafeCoffee,
    GamepadFinishAlreadyDrunkCoffee,
    can_leave_coffee_menu,
    can_order_free_coffee,
    coffee_already_drunk_prompt,
    read_coffee_selection,
)
from zzz_od.operation.gamepad.focus import has_filled_highlight
from zzz_od.operation.gamepad.gamepad_operation import GamepadMenuDelayMixin
from zzz_od.operation.gamepad.shop import (
    fail_shop_state,
    press_shop_action,
    save_shop_frame,
)
from zzz_od.operation.transport import Transport
from zzz_od.operation.turning.turn_compensation import AngleTurnCompensator
from zzz_od.operation.turning.turn_to_angle import turn_to_angle
from zzz_od.operation.wait_normal_world import WaitNormalWorld


class CoffeeApp(GamepadMenuDelayMixin, ZApplication):

    """咖啡店:每日免费点单 1 杯咖啡,恢复电量(体力)并获增益 buff。每日 1 次、04:00 重置。"""

    STATUS_EXTRA_COFFEE: ClassVar[str] = '不占用上限的咖啡'
    STATUS_WITHOUT_BENEFIT: ClassVar[str] = '没有增益的咖啡'
    STATUS_MACOS_EXTRA_COFFEE: ClassVar[str] = 'Mac 额外咖啡已完成'
    STATUS_MACOS_DIALOG_OPEN: ClassVar[str] = 'Mac 已在咖啡点单对话'
    STATUS_MACOS_REWARD_OPEN: ClassVar[str] = 'Mac 显式恢复电量奖励'
    STATUS_MACOS_LIST_OPEN: ClassVar[str] = 'Mac 已在六分街咖啡列表'
    STATUS_MACOS_LIST_ORDERED: ClassVar[str] = 'Mac 已提交六分街免费点单'
    STATUS_MACOS_LIST_SETTLED: ClassVar[str] = 'Mac 六分街电量已确认'
    STATUS_MACOS_LIST_DRUNK: ClassVar[str] = 'Mac 六分街识别今日已喝'

    def __init__(self, ctx: ZContext, resume_from_charge_reward: bool = False) -> None:
        """
        喝咖啡
        """
        ZApplication.__init__(
            self,
            ctx=ctx,
            app_id=coffee_app_const.APP_ID,
            op_name=coffee_app_const.APP_NAME,
        )

        self.config: CoffeeConfig = self.ctx.run_context.get_config(
            app_id=coffee_app_const.APP_ID,
            instance_idx=self.ctx.current_instance_idx,
            group_id=application_const.DEFAULT_GROUP_ID,
        )
        self.chosen_coffee: Coffee | None = None  # 选择的咖啡
        self.resume_from_charge_reward: bool = resume_from_charge_reward
        self.had_coffee_list: set[str] = set()  # 已经喝过的咖啡
        self._macos_list_back_sent: bool = False
        self._macos_list_drunk: bool = False
        self.turn_compensator: AngleTurnCompensator = AngleTurnCompensator(self.ctx.controller)

    def handle_init(self) -> None:
        """
        执行前的初始化 由子类实现
        注意初始化要全面 方便一个指令重复使用
        """
        self.turn_compensator.reset()
        self.retried_transport: bool = False
        if sys.platform == 'darwin':
            # 只保留本次执行已经点过的咖啡，跨日复用应用时重新读取游戏状态。
            self.chosen_coffee = None
            self.had_coffee_list.clear()
            self._macos_list_back_sent = False
            self._macos_list_drunk = False

    @node_from(from_name='等待咖啡店加载', success=False)
    @operation_node(name='传送', is_start_node=True)
    def transport(self) -> OperationRoundResult:
        if sys.platform == 'darwin' and self.resume_from_charge_reward:
            if self._macos_energy_reward_visible():
                return self.round_success(self.STATUS_MACOS_REWARD_OPEN)
            return self.round_fail('显式恢复咖啡奖励时未找到电量弹窗')
        if sys.platform == 'darwin' and self.config.transport_point == CoffeeTransportPoint.POINT_1.value.value:
            if coffee_already_drunk_prompt(self):
                return self.round_success(self.STATUS_MACOS_LIST_DRUNK)
            if read_coffee_selection(self) is not None:
                return self.round_success(self.STATUS_MACOS_LIST_OPEN)
        if self.previous_node.name == '等待咖啡店加载':
            if sys.platform == 'darwin':
                return fail_shop_state(self, '咖啡店', self.previous_node.status or '进入手柄咖啡店失败')
            if self.retried_transport:
                return self.round_fail(status='等待咖啡店加载失败，重传送超限')
            self.retried_transport = True

        if sys.platform == 'darwin' and self.last_screenshot is not None and self.round_by_find_area(
            self.last_screenshot, '咖啡店', '对话框标题-汀曼大师',
        ).is_success:
            save_shop_frame(self, '咖啡店', '从当前点单对话恢复')
            return self.round_success(self.STATUS_MACOS_DIALOG_OPEN)

        self.turn_compensator.clear_pending_sample()
        item = get_config_item_from_enum(CoffeeTransportPoint, self.config.transport_point)
        if sys.platform == 'darwin':
            from zzz_od.operation.gamepad.transport import GamepadTransport

            return self.round_by_op_result(
                GamepadTransport(self.ctx, item.area_name, item.tp_name).execute()
            )
        op = Transport(self.ctx, item.area_name, item.tp_name, wait_at_last=False)
        return self.round_by_op_result(op.execute())

    def _macos_energy_reward_visible(self) -> bool:
        """获得、电量和黄色确认须同时可见，不确认其他通用奖励。"""
        area = self.ctx.screen_loader.get_area('咖啡店', '手柄-电量奖励')
        if area is None or self.last_screenshot is None:
            return False
        texts = self.ctx.ocr.crop_and_run_ocr(self.last_screenshot, area.rect)
        normalized = {''.join(text.split()): matches for text, matches in texts.items()}
        if not all(name in normalized for name in ('电量', '确认')):
            return False
        title = self.ctx.screen_loader.get_area('道具处理-获得', '标题-获得')
        if title is None:
            return False
        title_words = self.ctx.ocr.crop_and_run_ocr(self.last_screenshot, title.rect)
        if not any(''.join(word.split()) == '获得' for word in title_words):
            return False
        confirm = normalized['确认'].max
        rect = area.rect
        image = self.last_screenshot[rect.y1:rect.y2, rect.x1:rect.x2]
        return confirm is not None and has_filled_highlight(image, confirm.rect, 'yellow')

    @node_from(from_name='传送')
    @operation_node(name='等待大世界加载', node_max_retry_times=60)
    def wait_world(self) -> OperationRoundResult:
        if sys.platform == 'darwin' and self.config.transport_point == CoffeeTransportPoint.POINT_1.value.value:
            if read_coffee_selection(self) is not None:
                return self.round_success('点单')
        else:
            result = self.round_by_find_area(self.last_screenshot, '咖啡店', '点单')
            if result.is_success:
                return self.round_success(result.status)

        op = WaitNormalWorld(self.ctx, check_once=True)
        result = self.round_by_op_result(op.execute())
        if result.is_success:
            return self.round_success(result.status)

        return self.round_retry(status=result.status, wait=1)

    @node_from(from_name='等待大世界加载')
    @operation_node(name='移动交互', node_max_retry_times=10)
    def move_and_interact(self) -> OperationRoundResult:
        """
        六分街-咖啡店：转向正西后前移再交互
        澄辉坪-汀曼咖啡 / 布亚斯特城区-片刻闲：传送落点已正对入口，直接交互
        :return:
        """
        if sys.platform == 'darwin' and self.config.transport_point == CoffeeTransportPoint.POINT_1.value.value:
            from zzz_od.operation.gamepad.shop_approach import GamepadApproachShop

            return self.round_by_op_result(GamepadApproachShop(self.ctx, '咖啡店').execute())
        if sys.platform != 'darwin' and self.config.transport_point == CoffeeTransportPoint.POINT_1.value.value:
            result = turn_to_angle(self, target_angle=180, turn_status='转向正西')
            if not result.is_success:
                return result
            self.ctx.controller.move_w(press=True, press_time=1, release=True)

        time.sleep(1) # 防止交互无效 issue #2405 #2395 #2328
        self.ctx.controller.interact(press=True, press_time=0.2, release=True)
        return self.round_success()

    @node_from(from_name='移动交互')
    @operation_node(name='等待咖啡店加载', node_max_retry_times=10)
    def wait_coffee_shop(self) -> OperationRoundResult:
        # 画面加载的时候，是滑动出现的，点单出现的时候，还未必能点击选中咖啡，因此要success_wait
        if self.config.transport_point == CoffeeTransportPoint.POINT_1.value.value:  #六分街-咖啡店
            if sys.platform == 'darwin':
                if read_coffee_selection(self) is not None:
                    return self.round_success()
                return self.round_retry('等待六分街咖啡列表', wait=0.8)
            return self.round_by_find_area(self.last_screenshot, '咖啡店', '点单',
                                           success_wait=1, retry_wait=1)

        result = self.round_by_find_area(self.last_screenshot, '咖啡店', '对话框标题-汀曼大师')
        if result.is_success:
            return self.round_success(status='对话点单', wait=3)  # 新版咖啡店
        return self.round_retry(status='等待对话框加载', wait=1)  # issue #2301

    @node_from(from_name='等待咖啡店加载', status='对话点单')
    @node_from(from_name='电量确认', status=STATUS_MACOS_EXTRA_COFFEE)
    @node_from(from_name='传送', status=STATUS_MACOS_DIALOG_OPEN)
    @operation_node(name='对话选咖啡', node_max_retry_times=10)
    def dialog_choose_coffee(self) -> OperationRoundResult:
        """推进对话点单分支，直到出现咖啡选项或回到大世界"""
        if sys.platform == 'darwin':
            return self._gamepad_choose_dialog_coffee()
        # 标题会持续到对话结束，消失后按已喝过收尾
        result = self.round_by_find_area(self.last_screenshot, '咖啡店', '对话框标题-汀曼大师')
        if not result.is_success:
            return self.round_success(status='已喝过', wait=1)

        to_choose_list = self._get_coffee_to_choose()

        # 背景文字会干扰 OCR，不能根据区域内是否有文字判断状态，只尝试当天候选咖啡名
        area = self.ctx.screen_loader.get_area('咖啡店', '右侧选项区域')
        result = self.round_by_ocr_and_click_by_priority(to_choose_list, area=area)
        if result.is_success:
            self.chosen_coffee = self.ctx.compendium_service.name_2_coffee[result.status]
            self.had_coffee_list.add(result.status)
            if self.config.transport_point == CoffeeTransportPoint.POINT_3.value.value:
                return self.round_success(status='点单后跳过', wait=1)
            return self.round_success(status='已点单', wait=1)

        # 没有命中候选咖啡时说明当前是纯对话框，识别并点击标题推进，不依赖具体台词
        result = self.round_by_find_and_click_area(self.last_screenshot, '咖啡店', '对话框标题-汀曼大师')
        if result.is_success:
            return self.round_wait(status='继续对话', wait=1)
        return result

    def _gamepad_choose_dialog_coffee(self) -> OperationRoundResult:
        """保留候选优先级，由公共手柄对话操作确认当前焦点。"""
        from zzz_od.operation.gamepad.dialog import GamepadChooseDialogOption

        if self.last_screenshot is None:
            return self.round_retry('截图无效', wait=1)
        if self.node_clicked:
            return fail_shop_state(self, '咖啡店', '点单动作已发送，不重复消耗每日机会')
        title = self.round_by_find_area(self.last_screenshot, '咖啡店', '对话框标题-汀曼大师')
        if not title.is_success:
            # 不把加载空白或未知页面误判成已经喝过。
            world = self.round_by_find_area(self.last_screenshot, '大世界-普通', '快捷手册')
            if world.is_success:
                save_shop_frame(self, '咖啡店', '已喝过_返回大世界')
                return self.round_success('已喝过', wait=1)
            save_shop_frame(self, '咖啡店', '未知对话画面')
            return self.round_retry('等待咖啡对话或大世界', wait=1)

        if self.round_by_find_area(self.last_screenshot, '咖啡店', '手柄-今日已喝').is_success:
            if save_shop_frame(self, '咖啡店', '今日已喝') is None:
                return self.round_fail('未能保存已喝咖啡提示')
            self.ctx.controller.btn_tap('south')
            return self.round_success('已喝过', wait=1)

        area = self.ctx.screen_loader.get_area('咖啡店', '右侧选项区域')
        if area is None:
            return fail_shop_state(self, '咖啡店', '咖啡店对话选项区域未配置')
        texts = self.ctx.ocr.crop_and_run_ocr(self.last_screenshot, area.rect)
        tinman_only = getattr(self.ctx, 'macos_tinman_only', False)
        candidates = self._get_coffee_to_choose()
        if tinman_only:
            # 专用模式只接受已核实的完整点单句；不接受疑问、否定或套餐。
            def normalize_tinman_line(text: str) -> str:
                return ''.join(unicodedata.normalize('NFKC', text).split()).removesuffix('!')

            exact_matches = [(text, matches) for text, matches in texts.items()
                             if normalize_tinman_line(text) == '请来一杯汀曼特调']
            if candidates != ['汀曼特调'] or len(exact_matches) != 1 or len(exact_matches[0][1]) != 1:
                return fail_shop_state(self, '咖啡店', '无法唯一确认汀曼特调完整点单选项')
            exact_options = [exact_matches[0][0]]
        for coffee_name in candidates:
            target = gt(coffee_name, 'game')
            options = exact_options if tinman_only else [
                text for text in texts if target in text or str_utils.find_by_lcs(target, text, percent=0.8)
            ]
            if len(options) != 1:
                continue
            if save_shop_frame(self, '咖啡店', f'{coffee_name}_点单前') is None:
                return self.round_fail('未能保存咖啡点单前画面')
            self.node_clicked = True
            # 对话中的完整句子是“请来一杯汀曼特调！”，不能只把咖啡名传给精确选项匹配。
            dialog = (GamepadChooseDialogOption(self.ctx, options[0], single_confirmation=True)
                      if tinman_only else GamepadChooseDialogOption(self.ctx, options[0]))
            result = self.round_by_op_result(dialog.execute())
            self.screenshot()
            if save_shop_frame(self, '咖啡店', f'{coffee_name}_点单后') is None:
                return self.round_fail('未能保存咖啡点单后画面')
            if not result.is_success:
                return result
            self.chosen_coffee = self.ctx.compendium_service.name_2_coffee[coffee_name]
            self.had_coffee_list.add(coffee_name)
            if not tinman_only and self.config.transport_point == CoffeeTransportPoint.POINT_3.value.value:
                return self.round_success('点单后跳过', wait=1)
            return self.round_success('已点单', wait=1)
        result = press_shop_action(self, '咖啡店', '继续对话')
        if result.is_success:
            return self.round_retry('继续对话', wait=1)
        return result

    @node_from(from_name='等待大世界加载', status='点单')
    @node_from(from_name='等待咖啡店加载')
    @node_from(from_name='电量确认', status=STATUS_EXTRA_COFFEE)
    @node_from(from_name='传送', status=STATUS_MACOS_LIST_OPEN)
    @node_from(from_name='核对手柄列表咖啡结果', status=STATUS_MACOS_EXTRA_COFFEE)
    @operation_node(name='选择咖啡')
    def choose_coffee(self) -> OperationRoundResult:
        if sys.platform == 'darwin':
            result = GamepadChooseCafeCoffee(self.ctx, self._get_coffee_to_choose()).execute()
            if result.success:
                self.chosen_coffee = self.ctx.compendium_service.name_2_coffee[result.status]
            return self.round_by_op_result(result)
        to_choose_list = self._get_coffee_to_choose()

        # from one_dragon.utils import debug_utils
        # screen = debug_utils.get_debug_image('424905412-5c9df2d3-186d-4be5-a610-865553fd6adb')
        area = self.ctx.screen_loader.get_area('咖啡店', '咖啡列表')
        part = cv2_utils.crop_image_only(self.last_screenshot, area.rect)
        mask = cv2.inRange(part,
                           np.array([220, 220, 220], dtype=np.uint8),
                           np.array([255, 255, 255], dtype=np.uint8))
        to_ocr = cv2.bitwise_and(part, part, mask=cv2_utils.dilate(mask, 5))

        ocr_result_map = self.ctx.ocr.run_ocr(to_ocr)
        ocr_result_list: list[str] = []
        mrl_list: list[MatchResultList] = []
        for ocr_result, mrl in ocr_result_map.items():
            ocr_result_list.append(ocr_result)
            mrl_list.append(mrl)

        for lcs_percent in [0.8, 0.6, 0.4]:
            for coffee_name in to_choose_list:
                results = difflib.get_close_matches(gt(coffee_name, 'game'), ocr_result_list, n=1)
                if results is None or len(results) == 0:
                    continue

                if not str_utils.find_by_lcs(gt(coffee_name, 'game'), results[0], percent=lcs_percent):
                    continue

                # 对于浓淡二字特殊判断
                if coffee_name.find('浓') > -1 and results[0].find('浓') == -1:
                    continue
                if results[0].find('浓') > -1 and coffee_name.find('浓') == -1:
                    continue

                if coffee_name.find('淡') > -1 and results[0].find('淡') == -1:
                    continue
                if results[0].find('淡') > -1 and coffee_name.find('淡') == -1:
                    continue

                mrl = mrl_list[ocr_result_list.index(results[0])]
                self.chosen_coffee = self.ctx.compendium_service.name_2_coffee[coffee_name]
                time.sleep(0.5)  # 暂停半秒以防点不到咖啡
                self.ctx.controller.click(mrl.max.center + area.left_top + Point(0, -50))
                return self.round_success(self.chosen_coffee.coffee_name, wait=0.5)

        return self.round_retry(status='没找到目标咖啡', wait=1)

    def _get_coffee_to_choose(self) -> list[str]:
        """获取候选咖啡，额外咖啡喝完后固定选择汀曼特调"""
        if getattr(self.ctx, 'macos_tinman_only', False):
            return [] if '汀曼特调' in self.had_coffee_list else ['汀曼特调']
        to_choose_list: list[str] = []
        for coffee in self.ctx.compendium_service.get_extra_coffee_list():
            if coffee.coffee_name in self.had_coffee_list:
                continue
            to_choose_list.append(coffee.coffee_name)

        tinman_coffee = '汀曼特调'
        if tinman_coffee not in self.had_coffee_list:
            to_choose_list.append(tinman_coffee)
        return to_choose_list

    @node_from(from_name='选择咖啡')
    @operation_node(name='点单')
    def order_coffee(self) -> OperationRoundResult:
        if sys.platform == 'darwin':
            current = read_coffee_selection(self)
            if self.chosen_coffee is None or current is None or current[0] != self.chosen_coffee.coffee_name:
                return fail_shop_state(self, '咖啡店', '点单前未确认当前焦点与所选咖啡一致')
            if self.node_clicked or not can_order_free_coffee(self, selected_coffee=current[0]):
                return fail_shop_state(self, '咖啡店', '未确认可用的每日免费点单')
            if save_shop_frame(self, '咖啡店', '六分街免费点单前') is None:
                return self.round_fail('未能保存六分街点单前画面')
            self.node_clicked = True
            self.ctx.controller.btn_tap('south')
            self.had_coffee_list.add(self.chosen_coffee.coffee_name)
            return self.round_success(self.STATUS_MACOS_LIST_ORDERED, wait=1)
        result = self.round_by_find_and_click_area(self.last_screenshot, '咖啡店', '点单')
        if result.is_success:
            self.had_coffee_list.add(self.chosen_coffee.coffee_name)
            if self.chosen_coffee.extra:
                return self.round_success(status=CoffeeApp.STATUS_EXTRA_COFFEE, wait=0.5)
            elif self.chosen_coffee.without_benefit:
                return self.round_success(status=CoffeeApp.STATUS_WITHOUT_BENEFIT, wait=0.5)
            else:
                return self.round_success(wait=3)
        return self.round_retry(wait=1)

    @node_from(from_name='点单', status=STATUS_EXTRA_COFFEE)
    @operation_node(name='不占用点单确认')
    def extra_order_confirm(self) -> OperationRoundResult:
        if sys.platform == 'darwin':
            for area_name in ('对话框确认', '不可贪杯确认'):
                if self.round_by_find_area(self.last_screenshot, '咖啡店', area_name).is_success:
                    return press_shop_action(self, '咖啡店', area_name)
            return self.round_retry('等待额外咖啡确认', wait=1)
        result = self.round_by_find_and_click_area(self.last_screenshot, '咖啡店', '对话框确认')
        if result.is_success:
            return self.round_success(result.status, wait=1)

        result = self.round_by_find_and_click_area(self.last_screenshot, '咖啡店', '不可贪杯确认')
        if result.is_success:
            return self.round_success(result.status, wait=1)

        return self.round_retry(wait=1)

    @node_from(from_name='点单')
    @node_from(from_name='不占用点单确认')
    @node_from(from_name='对话选咖啡', status='点单后跳过')  # 片刻闲首次点单后的动画可在此跳过
    @operation_node(name='点单后跳过')
    def skip_after_order(self) -> OperationRoundResult:
        result = self.round_by_find_area(self.last_screenshot, '咖啡店', '电量确认')
        if result.is_success:
            return self.round_success(result.status)

        if sys.platform == 'darwin':
            result = self.round_by_find_area(self.last_screenshot, '咖啡店', '不可贪杯确认')
            if result.is_success:
                return press_shop_action(self, '咖啡店', '不可贪杯确认')
            # 原生手柄无需 PC 的显鼠标拖动；没有跳过键证据时等待动画。
            save_shop_frame(self, '咖啡店', '等待动画_结果尚未出现')
            return self.round_retry('等待咖啡动画结束', wait=5)

        # 这个点击很怪 需要多点几次
        # 原因是绝区零逆天按钮, 需要先拖鼠标, 让鼠标显形才能点击
        result = self.round_by_find_area(self.last_screenshot, '咖啡店', '点单后跳过')
        if result.is_success:
            area = self.ctx.screen_loader.get_area('咖啡店', '点单后跳过')
            self.ctx.controller.drag_to(start=area.left_top, end=area.center, duration=0.2)
            self.ctx.controller.click()
            return self.round_success(result.status, wait=1)

        result = self.round_by_find_and_click_area(self.last_screenshot, '咖啡店', '不可贪杯确认')
        if result.is_success:
            return self.round_success(result.status, wait=1)

        return self.round_retry(result.status, wait=1)

    @node_from(from_name='点单后跳过')
    @node_from(from_name='对话选咖啡', status='已点单')
    @node_from(from_name='传送', status=STATUS_MACOS_REWARD_OPEN)
    @node_notify(when=NotifyTiming.CURRENT_SUCCESS)
    @operation_node(name='电量确认')
    def charge_confirm(self) -> OperationRoundResult:
        if sys.platform == 'darwin':
            if self.chosen_coffee is None and not self.resume_from_charge_reward:
                return fail_shop_state(self, '咖啡店', '电量确认前未记录所选咖啡')
            if not self._macos_energy_reward_visible():
                save_shop_frame(self, '咖啡店', '点单后等待确认')
                return self.round_retry('等待咖啡动画及电量确认，未发送新输入', wait=2)
            if save_shop_frame(self, '咖啡店', '电量奖励确认前') is None:
                return self.round_fail('未能保存电量奖励画面')
            self.ctx.controller.btn_tap('south')
            if self.chosen_coffee is not None and self.chosen_coffee.extra:
                return self.round_success(CoffeeApp.STATUS_MACOS_EXTRA_COFFEE, wait=1)
            return self.round_success(wait=1)
        result = self.round_by_find_and_click_area(self.last_screenshot, '咖啡店', '电量确认')

        if result.is_success:
            if self.chosen_coffee.extra:
                return self.round_success(CoffeeApp.STATUS_EXTRA_COFFEE, wait=1)
            else:
                return self.round_success(wait=1)

        return self.round_retry(wait=1)

    @node_from(from_name='点单', status=STATUS_MACOS_LIST_ORDERED)
    @node_notify(when=NotifyTiming.CURRENT_SUCCESS)
    @operation_node(name='核对手柄列表咖啡结果', node_max_retry_times=12, timeout_seconds=30)
    def confirm_macos_list_order(self) -> OperationRoundResult:
        if coffee_already_drunk_prompt(self):
            return self.round_success(self.STATUS_MACOS_LIST_DRUNK)
        result = self.charge_confirm()
        if result.is_success and result.status != self.STATUS_MACOS_EXTRA_COFFEE:
            return self.round_success(self.STATUS_MACOS_LIST_SETTLED)
        return result

    @node_from(from_name='传送', status=STATUS_MACOS_LIST_DRUNK)
    @node_from(from_name='核对手柄列表咖啡结果', status=STATUS_MACOS_LIST_DRUNK)
    @operation_node(name='六分街已喝咖啡返回', screenshot_before_round=False, timeout_seconds=25)
    def finish_macos_coffee_list_already_drunk(self) -> OperationRoundResult:
        result = GamepadFinishAlreadyDrunkCoffee(self.ctx).execute()
        self._macos_list_drunk = result.success
        return self.round_by_op_result(result)

    @node_from(from_name='不占用点单确认', status='不可贪杯确认')  # 已经喝过了
    @node_from(from_name='点单后跳过', status='不可贪杯确认')  # 已经喝过了
    @node_from(from_name='对话选咖啡', status='已喝过')  # 已经喝过了
    @node_from(from_name='电量确认')
    @node_from(from_name='核对手柄列表咖啡结果', status=STATUS_MACOS_LIST_SETTLED)
    @operation_node(name='返回大世界')
    def back_to_world(self) -> OperationRoundResult:
        if sys.platform == 'darwin':
            result = self.round_by_find_area(self.last_screenshot, '大世界-普通', '快捷手册')
            if result.is_success:
                save_shop_frame(self, '咖啡店', '完成_返回大世界')
                return self.round_success()
            if (
                self.config.transport_point == CoffeeTransportPoint.POINT_1.value.value
                and not self._macos_list_back_sent
                and read_coffee_selection(self) is not None
                and can_leave_coffee_menu(self)
            ):
                self._macos_list_back_sent = True
                self.ctx.controller.btn_tap('east')
            return self.round_retry('等待咖啡确认后返回大世界', wait=1)
        op = BackToNormalWorld(self.ctx)
        return self.round_by_op_result(op.execute())

    @node_from(from_name='返回大世界')
    @node_from(from_name='六分街已喝咖啡返回')
    @operation_node(name='结束后运行体力计划')
    def charge_plan_afterwards(self) -> OperationRoundResult:
        if self.config.run_charge_plan_afterwards:
            op = self.ctx.run_context.get_application(
                app_id=charge_plan_const.APP_ID,
                instance_idx=self.ctx.current_instance_idx,
                group_id=application_const.DEFAULT_GROUP_ID,
            )
            return self.round_by_op_result(op.execute())
        return self.round_success('今日已喝' if self._macos_list_drunk else '无需运行')


def __debug():
    ctx = ZContext()
    ctx.init()
    ctx.run_context.start_running()
    app = CoffeeApp(ctx)
    app.chosen_coffee = ctx.compendium_service.name_2_coffee['汀曼特调']
    # app.had_coffee_list.add('沙罗特调（浓）')
    # app.choose_coffee()
    app.execute()


if __name__ == '__main__':
    __debug()
