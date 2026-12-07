# Generic Command Demo：阈值与权重配置搜索

## 研究问题

在固定合成数据与独立确定性评估器下，调整阈值与权重缩放能否提升
`quality_score`？

## 项目自带资源

- `generate.py`：生成 120 条确定性合成数据，划分为 dev 72 / validation 24 / holdout 24。
- `baseline.py`：固定阈值 0.65 的规则基线，只读取公开特征。
- `candidate.py`：读取配置（threshold、weight_scale）并输出预测。
- `evaluator.py`：独立确定性评估器，读取标签与预测，输出 `quality_score` 与 `accuracy`。

## 评估协议

- 主指标：`quality_score`，0–100，maximize，最小改进 0.5。
- 数据集：`generic_threshold_benchmark_v1`，synthetic，120 条，72/24/24。
- 冻结后只执行一次 holdout；不依据 holdout 反馈继续调参。
- 候选代码不得读取标签、修改 Evaluator 或写结果文件；平台只向候选传递公开特征与配置。

## 运行

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_generic_engine.py -q
```

该示例用于验证通用执行器；合成数据上的结果不代表真实业务质量。