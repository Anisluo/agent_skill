# ltspice_skill

一个 Claude Code skill：用 Python 生成**模块化、分层、连线清楚**的 LTspice 原理图（.asc），然后导出网表、仿真验证。

- 顶层只放功能模块（block 符号），模块之间用真实连线连接，信号从左到右，反馈沿底部返回
- 每个模块双击进入自己的子原理图，里面的器件同样是连线而不是散落的网络标签
- `scripts/ltsch.py`：从 .asy 读取引脚坐标，按引脚名连线（支持 8 种旋转/镜像），保存时检查开路引脚、悬空线头、引脚落在导线中间等连接问题，并封装 `-netlist` / `-b` 仿真
- `scripts/ltrender.py`：不打开 LTspice 就能检查和查看原理图——估算每段文字的范围，报告文字与文字/导线/符号重叠，并按 .asy 图形把原理图渲染成 PNG（问题处用红框标出）
- `examples/sar/`：4 位 SAR ADC 示例（S/H / 比较器 / SAR 逻辑 / R-2R DAC），`python make_sar.py` 生成并逐个核对 20 次转换的码值
- `examples/pll/`：电荷泵 PLL 示例（PFD / CP / LF / VCO / ÷10 约翰逊计数器），`python make_pll.py` 一键生成、检查、仿真，锁定后 vc ≈ 1.000 V，f_out = 10 MHz

## 安装

把 `ltspice_skill` 目录复制到 `~/.claude/skills/`（或项目的 `.claude/skills/`）。需要 Python 3 + numpy 和 LTspice（找不到时设置环境变量 `LTSPICE_EXE`）。

详细用法和布局规则见 [SKILL.md](SKILL.md)。
