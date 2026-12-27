"""统一说明 Mac 应用适配范围，保留原有任务与配置。"""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING

from one_dragon.base.config.one_dragon_config import AfterDoneOpEnum, InstanceRun
from one_dragon.base.operation.application import application_const
from zzz_od.application.charge_plan import charge_plan_const
from zzz_od.application.city_fund import city_fund_const
from zzz_od.application.coffee import coffee_app_const
from zzz_od.application.email_app import email_app_const
from zzz_od.application.engagement_reward import engagement_reward_const
from zzz_od.application.random_play import random_play_const
from zzz_od.application.redemption_code import redemption_code_const

if TYPE_CHECKING:
    from zzz_od.context.zzz_context import ZContext


MACOS_CHARGE_PLAN_LIMITS: str = (
    'Mac 支持实战模拟室基础、晋升、音擎改装、技能材料，默认等级、默认保留已保存卡数或指定1至5张、当前编队或二十个预备编队；'
    '另支持区域巡防普通驱动盘副本（60电量）、专业挑战室材料（普通40或燃竭80，燃竭已验复写体·僭越者 80 电量胜利及不足返回）；支持恶名狩猎深度追猎（免费次数用尽后可指定等级，库萨里库 Lv.65 实测消耗 60 电量）；每场核对目标与实际消耗。区域巡防培养目标已验收；合成电池支持单枚，实际合成已验证，计数与延迟回执收尾已回放；已验证模拟室活动五卡双倍及普通巡防连续调度。模拟室培养已验技能专项识别和电量不足返回。巡防多倍活动待正例。普通模拟室、默认等级普通巡防和已关闭燃竭的专业挑战室支持储蓄、电池及储蓄优先的混合补电。使用储蓄须设置本日额度。普通巡防储蓄实机核账通过，专业挑战室以太电池实机核账通过，混合来源已回放'
)
MACOS_APP_SUMMARY: str = (
    'Mac 已支持阿朔占卜、录像店、汀曼咖啡、体力计划、活跃度奖励、丽都周纪和丽都城募；'
    '恶名狩猎可自由选择原副本数据中的 Boss，迷失之地支持战线肃清悬赏任务，其他任务以卡片上的适配提示为准'
)
MACOS_SUPPORTED_APP_IDS: frozenset[str] = frozenset({
    application_const.ONE_DRAGON_APP_ID,
    charge_plan_const.APP_ID,
    random_play_const.APP_ID,
    coffee_app_const.APP_ID,
    city_fund_const.APP_ID,
    engagement_reward_const.APP_ID,
    email_app_const.APP_ID,
    redemption_code_const.APP_ID,
    'daily_signin',
    'ridu_weekly',
    'notorious_hunt',
    'mouse_sensitivity_checker',
    'lost_void',
    'hollow_eval_speed',
    'withered_domain',
    'auto_battle',
    'dodge_assistant',
    'commission_assistant',
    'suibian_temple',
    'predefined_team_checker',
    'intel_board',
    'notify',
    'shiyu_defense',
    'drive_disc_dismantle',
})


def get_macos_app_limits(app_id: str) -> str:
    """让每个任务显示自身范围，避免商店按钮误显示战斗限制。"""
    return {
        'drive_disc_dismantle': 'Mac 按原配置筛选驱动盘，核对游戏的未装备和未锁定规则。已适配 A 级确认，遇到其他未建档的品质确认会停止。',
        'shiyu_defense': 'Mac 支持剧变普通双阶段及第五防线三间。第五防线可保留已有成绩并续打，已实机核对 5/5 和当前档位领奖。',
        'notify': 'Mac 使用当前账户的运行记录和通知渠道发送结果汇总，列出成功、失败及可用的体力估算。',
        'intel_board': 'Mac 支持恶名狩猎和专业挑战室的零电量战斗代行，不接剧情；第一队叶瞬光完整周期1000及返回已验，其他队伍沿原成员核对与战斗策略',
        'auto_battle': 'Mac 原生手柄独立助手：沿原策略等待战斗，支持暂停、恢复、停止及释放；从大世界、手柄战斗或战况菜单启动',
        'commission_assistant': 'Mac 支持普通手柄对话和首末选项，运行中通过界面按钮切换闪避或自动战斗。暂不处理剧情跳过、短信、钓鱼和空洞事件。',
        'dodge_assistant': 'Mac 原生手柄闪避助手使用画面闪光与游戏声音识别，沿原策略等待战斗，支持暂停、恢复、停止及释放；不在菜单继续输出',
        'suibian_temple': 'Mac 支持已完成自动托管的领取与续开；进行中的托管保留至完成。手动游历、饮茶仙、制造、售卖及购买尚未适配，启用时会明确停止',
        'predefined_team_checker': 'Mac 与 Windows 一致：按游戏槽位自动同步识别到的队名和成员，保留原战斗策略；没有识别到成员的卡片跳过',
        'daily_signin': 'Mac 支持阿朔占卜和结果页续接；报刊亭首次刮奖领取和已揭卡返回均已实测，支持已领取跳过；吼吼饼铺待适配',
        'mouse_sensitivity_checker': 'Mac 在迷失之地入口层用唯一交互图标双向校准右摇杆，保存到当前账户；不修改 Windows 鼠标参数',
        'withered_domain': 'Mac 按原挑战方案走格，支持旧都列车、施工废墟和巨厦遗骸选关。旧都列车内部已实测续接通关，新开整局、其他难度、额外提前退出和周期上限待复验。保留行动须与计划一致。',
        'hollow_eval_speed': 'Mac 施工废墟内部，按原速刷配置运行。核实业绩后按计划续开，未开门的空点与无业绩结算同时确认后停刷。实机分段验证，正收益连续续开待复验。会减少周期丁尼。',
        'lost_void': 'Mac 战线肃清：活性维持或0至12、原预备编队、金币商店、悬赏领奖及刷满业绩或周期奖励目标，单项运行可续接中断挑战及已刷新的商店；0活性首次悬赏整链、7活性第一队完整通关已验，其他副本模式及血量购买尚未适配',
        'notorious_hunt': 'Mac 支持自由选择原副本数据中的Boss及原难度、鸣徽、编队；库萨里库免费周期、双子和未知无报酬已实测，按实际次数与结果更新计划',
        'ridu_weekly': 'Mac 支持领取已完成九宫格积分与积分特赏，不代做周任务',
        charge_plan_const.APP_ID: MACOS_CHARGE_PLAN_LIMITS,
        random_play_const.APP_ID: 'Mac 支持澄辉坪营业点和录像店柜台，可按原候选配置确认宣传员并推荐上架；指定仪玄及柜台营业中返回分支已实测，营业中不更换',
        coffee_app_const.APP_ID: 'Mac 支持澄辉坪汀曼咖啡和六分街咖啡店，单项可限定汀曼特调。六分街首杯免费点单获得 80 电量、已喝提示和返回大世界均已实测',
        redemption_code_const.APP_ID: 'Mac 独立任务和 CLI 均可查看国服目录并明确兑换一枚；不加入日活或领取邮件',
        email_app_const.APP_ID: 'Mac 独立任务勾选全部领取，或在 CLI 指定 --claim-all。不加入日活，不删除邮件或打开链接',
        engagement_reward_const.APP_ID: 'Mac 支持活跃度领奖、满档判断及已领取跳过',
        city_fund_const.APP_ID: 'Mac 支持现有成长任务与等级奖励领取，不购买等级或升级计划',
    }.get(app_id, MACOS_APP_SUMMARY)


def get_macos_app_unavailable_reason(app_id: str) -> str | None:
    """只限制 Mac 运行，不更改应用注册、顺序与启用状态。"""
    if sys.platform != 'darwin' or app_id in MACOS_SUPPORTED_APP_IDS:
        return None
    return 'Mac暂未适配，此应用仍可查看和配置'


def get_macos_one_dragon_unavailable_reason(ctx: ZContext) -> str | None:
    """运行前检查当前实例与启用任务，不静默跳过用户配置。"""
    if sys.platform != 'darwin':
        return None
    config = ctx.one_dragon_config
    if config.instance_run == InstanceRun.ALL.value.value:
        instances = config.instance_list_in_od
        if len(instances) > 1 or (
            instances and instances[0].idx != ctx.current_instance_idx
        ):
            return 'Mac 多账号运行暂未适配，请将运行实例设为「仅运行当前」'
    if config.after_done != AfterDoneOpEnum.NONE.value.value:
        return 'Mac 的结束后操作暂未适配，请将「结束后」设为「无」'

    group = ctx.app_group_manager.get_one_dragon_group_config(ctx.current_instance_idx)
    if any(item.enabled and item.app_id == email_app_const.APP_ID for item in group.app_list):
        return 'Mac 邮件只支持单项手动领取，请先取消一条龙组中的邮件选项'
    if any(item.enabled and item.app_id == redemption_code_const.APP_ID for item in group.app_list):
        return 'Mac 兑换码仅支持单项手动兑换，请先取消一条龙组中的兑换码选项'
    unsupported = [
        item.app_name or item.app_id
        for item in group.app_list
        if item.enabled and get_macos_app_unavailable_reason(item.app_id) is not None
    ]
    if unsupported:
        return f'Mac暂未适配已启用的任务：{"、".join(unsupported)}。请关闭这些任务后再开始'
    return None
