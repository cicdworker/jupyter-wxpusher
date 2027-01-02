# Jupyter 长任务提醒 · WxPusher

训练模型要半小时，改一行参数只要半秒。这个 IPython 扩展按**单个交互单元**计时，达到阈值后，等单元结束再提醒。默认只在输出区预览，阈值为 60 秒。无需修改训练函数，也不用把模型结果写进消息。

![三种运行结果和是否会提醒](cell-preview.png)

## 用三个单元试一遍

下载本仓库，检查 [wxpusher_notify.py](wxpusher_notify.py)，把它和 [try-it.ipynb](try-it.ipynb) 放在同一可信目录。在该目录启动全新的 Python / IPython 内核，打开练习本逐格运行。也可以在能导入该模块的 IPython 环境中，按以下步骤自己试。扩展本身只用 Python 标准库。

先在一格里加载扩展，把预览阈值调至 2 秒。

```python
%load_ext wxpusher_notify
import wxpusher_notify as wn
wn.preview(2)
```

然后**每行单独运行一格**，不要合并。整个演练无需配置，也不会联网发消息。

| 单元 | 正常情况下的结果 |
| --- | --- |
| `import time; time.sleep(0.2)` | 未满 2 秒，无提醒 |
| `time.sleep(3)` | 本地预览「Jupyter：长任务已完成。」 |
| `time.sleep(3); raise ValueError('demo')` | 保留原来的异常，另见本地预览「Jupyter：长任务执行失败。」 |

最后一个错误是故意触发的。「全部运行」可能在这里停下，请手动运行练习本最后的卸载格。

```python
%unload_ext wxpusher_notify
```

核验方法很简单，重新运行 `time.sleep(3)`，此时应当没有提醒。

## 三组一起跑，只看一次结果

如果一轮评估有 3 组参数，分成 3 格运行，每格都达到阈值时会触发 3 次提醒。把循环放进同一个单元，等整轮结束再判断成败。用 [批处理与补跑练习本](batch-retry.ipynb) 试试。把它和 `wxpusher_notify.py` 放在同一目录，在新内核中逐格运行，无需令牌。

| 动作 | 本地结果 | 正常情况下的预览 |
| --- | --- | --- |
| 第一次运行 A、B、C | 计算 3 组 | 完成 1 次 |
| 不改输入，重跑计算格 | 沿用 3 组结果 | 通常不到 1 秒，无提醒 |
| 按练习说明清空结果，把 B 设为空组 | A、C 都算完，最后抛错 | 失败 1 次 |
| 修好 B，保留内核，重跑输入格和计算格 | 只补 B | 完成 1 次 |

每次预览只有固定的成功或失败提示。分组、结果和错误留在本地。**补跑由练习代码实现**，扩展只判断整个单元的耗时和最终状态。次日换一批数据时，从第 1 个代码格重新开始。重启内核会清空示例结果。

## 只报失败，或只看下一格

从 v0.2.0 起，可以让正常跑完的单元保持安静。拿到新版本后，请先保存其他工作，换一个全新的私人内核，按上文加载扩展。已有内核可能仍在运行旧版。

先试[只报失败练习本](quiet.ipynb)。使用 `wn.preview(2, failures_only=True)`，同样等待 3 秒，正常算出结果时不会预览，抛出异常时才会显示失败提醒。把出错的一格修好再跑一次，成功后又会安静。演练不读取令牌，不会实发。

线程池里有一项报错，为什么没提醒？用[三组并行评估练习本](thread-pool.ipynb)对比 `wait()` 和 `job.result()`。前者等到任务结束，即使有任务失败，单元也可能正常返回。把等待和取结果放进同一格，让异常传回这个长单元，再补齐空组看看提醒如何变化。请从主分支单独下载这份练习本，搭配 v0.2.0 的扩展做本地预览，无需令牌。

下表的 `enable` **会开启真实发送**。请先按后文配置并核实收件，选需要的一行单独执行，再在下一格运行任务。以下各行都要求单元至少运行 60 秒。

| 希望手机怎样提醒 | 在任务前运行 |
| --- | --- |
| 后续每个长任务都提醒 | `wn.enable(60)` |
| 后续长任务只报失败 | `wn.enable(60, failures_only=True)` |
| 只关心下一格的完成或失败 | `wn.enable(60, once=True)` |
| 只关心下一格，且只报失败 | `wn.enable(60, once=True, failures_only=True)` |

**下一格**指同一内核接下来执行的第一个非空交互单元，按执行顺序判断。别在两格之间执行查看变量之类的命令。即使那一格太短、被中断，或设置为只报失败却执行成功，也会用掉这一次机会。之后回到本地预览，保留当前时长和失败筛选。要恢复默认预览可运行 `wn.preview()`。

举例来说，今晚只想知道训练出错，先单独运行最后一行，再运行训练格。训练一小时后抛出未捕获异常，会尝试发一次固定的失败提醒。若 20 秒就失败，或代码自行捕获了异常并正常返回，就不会发送。多个 notebook 共用内核时，其他 notebook 的执行也可能用掉这次机会。

## 想在手机上收件？

只在自己控制的、仅运行可信代码的 **Linux 或 macOS 私人内核**上启用。内核的同一系统用户可以读取私有文件，文件权限无法隔离以该用户运行的其他 notebook、扩展或代码。共享服务器、托管 notebook、Windows 用户建议只用预览。

1. 在 [WxPusher 官网](https://wxpusher.zjiecode.com/?utm_source=jupyter&utm_medium=integration&utm_campaign=cell-home&utm_content=guide-home) 了解收件方式，按 [个人推送 SPT 教程](https://wxpusher.zjiecode.com/docs/spt.html?utm_source=jupyter&utm_medium=integration&utm_campaign=cell-spt&utm_content=guide-spt#get) 获取自己的 SPT。请像保管密码一样保管它。
2. 在**内核运行的那台机器上**，用自己的系统账号打开私人终端。以下是首次配置命令，只能在终端执行，不能放进 notebook。看到无回显提示后再粘贴 SPT。命令只新建目录和文件，遇到同名目录会停止。已有配置时用可信本地编辑器检查，不要把令牌贴到命令行、聊天、仓库或截图中。

```sh
python3 -I - <<'PY'
from pathlib import Path
from getpass import getpass, GetPassWarning
import os
import re
import warnings

warnings.simplefilter("error", GetPassWarning)
token = getpass("SPT (hidden) ").strip()
if not re.fullmatch(r"SPT_[a-zA-Z0-9_-]+", token) or len(token) > 4096:
    raise SystemExit("请检查 SPT 格式")
os.umask(0o077)
folder = Path.home() / ".wxpusher-jupyter"
folder.mkdir(mode=0o700)
with (folder / "spt").open("x", encoding="ascii") as out:
    out.write(token)
PY
```

3. 文件应为 `~/.wxpusher-jupyter/spt`，仅含一行 SPT。目录权限须为 `700`，文件为 `600`，均由当前内核用户拥有，不使用符号链接。回到 notebook，若已卸载，重新运行第一格加载代码。**以下命令将向自己的手机实发一条测试**，确定要收件时再单独执行。

```python
wn.test()
```

4. 确认手机收到「Jupyter：这是手动发送的收件测试。」后，再另开一格运行以下命令。测试本身保持预览状态。接口受理不能证明手机已收到。

```python
wn.enable(60)
```

5. 在下一格运行你自己的训练、数据清洗或评估任务。预计训练 30 分钟，只关心超过 5 分钟的任务时，可改用 `wn.enable(300)`。想停止手机提醒就运行 `wn.preview(60)`，彻底移除当前内核的两个事件监听用 `%unload_ext wxpusher_notify`。重启内核后，需重新加载并显式启用。卸载不会删除配置文件，长期停用时自行移除文件并妥善处理令牌。

## 使用边界

- 阈值是正整数秒，按单元实际经过时间计算。忽略空白、静默执行以及模式切换所在格。嵌套执行计入最外层，按其最终状态判断。手动中断、取消和退出不发。只负责当前内核的交互执行，建议一个私人内核配一个 notebook。
- 代码若只提交了后台作业，单元结束时后台任务可能仍在运行。需要在单元内等待任务真正完成。代码自行捕获异常并正常返回时按完成处理。内核崩溃、断电或被杀掉时无法执行结束回调。
- 实发时用 HTTPS 提交单人 SPT、固定文本和文本类型。不会附加代码、输出、异常详情、单元编号、时长或时间戳。扩展不缓存令牌，每次发送都检查配置权限。预览模式不读取 SPT。
- 发送在结束回调中同步执行，可能推迟下一格。网络操作设置 4 秒套接字超时，域名解析等耗时可能更长。不跟随重定向，不自动重试。若接口未明确确认总结果和唯一收件项成功，自动切回预览。超时仍可能已送达，先核对手机再决定是否手动测试。
- 找不到模块时检查内核所在机器和工作目录。收不到时依次核对 SPT 是否属于自己、文件位置和权限、内核是否可连接公网、手机接收设置。切勿打印凭据或完整接口响应。

## 离线验证

在安装了 IPython 的独立 Python 环境中，在本目录执行 `python -B -m unittest -v test_wxpusher_notify`。测试使用模拟 HTTPS 客户端和合成配置。事件接口见 IPython 官方的[扩展说明](https://ipython.readthedocs.io/en/stable/config/extensions/index.html)与[执行回调说明](https://ipython.readthedocs.io/en/stable/config/callbacks.html)。

由 WxPusher 团队借助 AI 编写。这是独立扩展，与 Jupyter、IPython 官方无隶属关系。在 Python 3.12、IPython 9.19.1 的独立 InteractiveShell 中离线验证了事件行为和练习本代码，使用 nbformat 校验了文件结构。没有在浏览器前端或真实手机上验证，也没有发送真实消息。
