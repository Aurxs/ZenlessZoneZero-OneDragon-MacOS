# Mac fork 上游同步流程

本页供维护者从 OneDragon 原仓引入变更。安装用户只需[更新 Mac 版](../setup/macos.md#更新已有安装)。两台 Mac 之间通过个人仓交换已验证代码，目录与 NAS 的隔离见[手柄开发约定](macos_gamepad_workflow.md#两台-mac-与-nas-同步)。

**先核对差异，再在本地集成分支验证。** 影响 Mac 画面或操作的变更，必须在推送分支、合并个人主线之前核对 Mac 实拍与受影响的生产路径。历史同步记录仅说明当时做了什么。[2026-12-26 的逐项复核](macos_upstream_20261226.md)区分了首次合并和事后补验。

## 1. 核对两仓和目标

从主仓根目录执行。嵌套的 `zzz-od-test` 有自己的提交、暂存区和远端。先确认两次 `--show-toplevel` 指向不同仓库，防止测试目录意外解析到父仓。核对 [AGENTS.md](../../../AGENTS.md)、[通用开发流程](../development_workflow.md)及[近期记录](macos_migration_progress.md)。

| 目录 | origin（个人 fork，目标 main） | upstream（只读来源） |
|---|---|---|
| `.` | `Aurxs/ZenlessZoneZero-OneDragon-MacOS` | `OneDragon-Anything/ZenlessZoneZero-OneDragon` |
| `zzz-od-test` | `Aurxs/zzz-od-test` | `OneDragon-Anything/zzz-od-test` |

```sh
for repo in . zzz-od-test; do
  git -C "$repo" rev-parse --show-toplevel --is-shallow-repository
  git -C "$repo" status --short --branch
  git -C "$repo" branch -vv
  git -C "$repo" remote -v
  git -C "$repo" log -3 --oneline --decorate
done
```

先保留本地改动、尚未推送的提交和用户配置。遇到脏工作区、目录同步异常或分叉，先确认归属并隔离，不自动 stash、reset、清目录或覆盖实例。确认远端后再获取两边的主线。任一 fetch 失败时，不把缓存引用当作最新版本。

```sh
for repo in . zzz-od-test; do
  git -C "$repo" fetch --no-tags origin main || break
  git -C "$repo" fetch --no-tags upstream main || break
  git -C "$repo" show-ref --verify refs/heads/main refs/remotes/origin/main refs/remotes/upstream/main
  git -C "$repo" rev-list --left-right --count main...origin/main
  git -C "$repo" merge-base origin/main upstream/main
  git -C "$repo" rev-list --left-right --count origin/main...upstream/main
  git -C "$repo" log --reverse --oneline origin/main..upstream/main
  git -C "$repo" diff --stat origin/main...upstream/main
done
```

计数左列为左侧独有，右列为右侧独有。浅克隆缺共同祖先时按需加深相关历史再重算，不能强并无关历史。核对稀疏检出和缺失对象，测试若缺图，先查目标提交是否跟踪该文件。记录两个 fork 起点、共同祖先和本次实际采用的两个上游 SHA。

## 2. 按提交审查，再本地试合

逐条看 `git show --stat <sha>` 和相关文件差异，跟到真实调用端。记录「提交 → 平台 → 资源和调用点 → 验证方式 → 结果或缺口」。把测试仓对应提交与主仓行为配对，兼看中间提交删除后又恢复的内容和最终树。

- **仅 Windows**。核对平台分发、导入与打包，保留上游入口，不把 Win32 依赖带进 Mac 入口。
- **共用逻辑**。核对签名、空值、默认值、运行记录、GUI 和 CLI。模板改名、删除或动态合成要追踪所有引用，含 Mac 专用调用。依赖变更核对两平台及锁文件，不能整份选一侧。
- **Mac 也会走到的画面与操作**。逐项标出坐标、裁图原点、模板、颜色阈值、图标、手柄焦点、按键与返回条件。脚本引用的状态也要追到采样位置。即便 Git 无冲突也要核对。

在工作区干净、本地 main 可快进时先 `git merge --ff-only origin/main` 对齐对应 main，再从它建本轮独立分支。两仓都有变更时使用同名分支。各自在本地用 `git merge --no-ff <已审查的上游SHA>` 保留上游历史，解决冲突后核对暂存差异。适配和测试分开提交，保留 Windows 行为及 Mac 原应用、手柄、CLI、平台资源与用户已保存选项。没有变更的仓库无需空提交。

## 3. 根据影响选择验证

| 实际影响 | 合并前怎样验证 |
|---|---|
| 仅文档、只读获取、无游戏交互的宿主或无障碍信息读取 | 核对链接、范围、读取结果或相应宿主入口。确认没有改变游戏路径后可不开游戏 |
| 纯配置或 CLI 展示 | 对照已有与新实例语义，用实际入口帮助、预览和相关测试。若影响导航或启动操作，继续做下两项 |
| 位置、模板、识别或手柄动作 | 用 Mac 当前布局的新帧核位置，跑受影响的生产 Operation，确认动作后新帧及退出路径。补相似页、错误焦点或过期帧的拒绝测试 |
| 战斗识别与策略 | 对照前后台槽位、条形采样线、状态值和实际图标。优先获准的免费训练，只测相关成员与状态。未触发的支援、连携或首领提示逐项保留缺口 |

实机前核对游戏和 GUI 初态，避免并行持有采集或手柄。沿用[启动准备](macos_bootstrap.md)并确认手柄模式、窗口裁剪和 1920×1080 归一化。通过实际平台加载器检查公共区域叠加 `assets/game_data/platform/ios_gamepad/screen_patches/` 后的结果。差异走现有画面工具和平台适配，避免改公共坐标或生成缓存来迁就单一布局。

优先只读识别和可退出的页面。只在有页面、目标与唯一焦点证据时确认，等待新帧再核对。未知时停止留证，不能用手动补按、盲退或固定延时替代生产路径。不要为复验重跑已完成日活、领奖、花费资源或改写编队。结束后释放输入，关闭本次开启的进程。只记录可公开的结论，原始画面、日志、账号及实例数据留在本机。

缺角色、机会或安全入口时，分别写明实机通过、仅回放、仅静态核对和未验证项。受影响且必须实测的路径无法安全验证时，保留待验或拆出该部分，不默认通过。已知错误先修复再复测。无需重跑不相关的日活或全仓检查。

## 4. 聚焦检查与交付

使用现有环境，按改动选取测试。以下示例适用于启动、编队和状态条。替换为本轮实际文件，仅重跑失败或受新改动影响的部分。

```sh
PYTHONPATH=src uv run --no-sync python -m zzz_od.macos.cli --help
PYTHONPATH=src uv run --no-sync python -m zzz_od.macos.cli --app daily_signin --dry-run
PYTHONPATH=src uv run --no-sync pytest -q zzz-od-test/test/tools/macos/test_mac_bootstrap_game_session.py zzz-od-test/test/tools/macos/test_gamepad_predefined_team.py zzz-od-test/test/zzz_od/auto_battle/agent_state/test_agent_state_checker.py
uv run --no-sync ruff check src/zzz_od/operation/enter_game/mac_bootstrap_game_session.py zzz-od-test/test/tools/macos/test_mac_bootstrap_game_session.py
```

1. 两仓分别检查 `git diff --check`、`git diff --cached --check`、`git diff --stat origin/main...HEAD` 和最终文件清单。仅暂存目标路径。检查文档链接、用户数据、生成文件和配置边界。
2. 验证完成后再获取目标引用。基线移动时审查增量，重新集成并补受影响验证。按授权只推个人 `origin` 的工作分支。先开测试仓 PR，再在主仓 PR 描述关联测试仓。列出起止 SHA、检查和实机范围、未验证项。确认实际 PR 的仓库、分支、头提交、检查与审查状态，跳过或禁用的 CI 不能写成通过。
3. 按仓库保护先合测试仓再合主仓，保留合并历史。分别 fetch、切回干净的 main 并快进。比较 `git rev-parse HEAD`、`git rev-parse origin/main` 和 `git ls-remote origin refs/heads/main`，用 `git merge-base --is-ancestor <本轮上游SHA> HEAD` 核对包含关系，再查两仓状态。报告 PR、合并提交和剩余风险。同步不包含打包发布、部署或改写上游。
