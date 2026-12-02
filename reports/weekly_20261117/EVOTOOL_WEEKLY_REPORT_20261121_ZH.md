# EvoTool汇报

## 一、本周进度

按照上周提出的两个问题，完成了两组实验。

### 1.1 第一组：普通方法能恢复多少能力？

比较了：

1. 现有Population保留和最终部署方法；
2. 始终保存历史最佳完整策略；
3. 直接把两个历史策略的模块或规则合并。

### 1.2 第二组：同一项有效修改换个策略状态后还有效吗？

选择了三个历史Caller修改：g21、g23、g32，分别放到Initial、g4、g44三种Planner状态中。

实验规模：

- 13个完整策略状态；
- 56道独立unseen任务；
- 每个策略、每道题运行3轮；
- 另选3个代表性任务，补了36个包含Plan、工具和Caller参数的完整Trace。

## 二、第一组结果：保存历史最佳有用，但远远不够

### 2.1

三个搜索Seed的现有最终策略，在56道unseen任务上的平均成绩是：

```text
41.33 / 56
```

换成各自搜索过程中Selection表现最好的历史完整策略后，平均是：

```text
42.00 / 56
```

只提高了0.67题。

逐个Seed看：

| Seed | Current | History-best | 变化 |
|---:|---:|---:|---:|
| 42 | 45 | 46 | +1 |
| 43 | 45 | 44 | -1 |
| 44 | 34 | 36 | +2 |

也就是说，保存历史最佳有时有用，但并不稳定。Seed 43在Selection上更好的历史策略，到了unseen任务上反而少做对1题。

而且Seed 42、43都不是简单“多做对几题”，而是同时出现新增和回归，本质上仍然有能力交换。

### 2.2 直接合并历史策略

已有两组合并结果：

| 组合 | 两个组件成功题并集 | 合并后实际成功 | 丢失 |
|---|---:|---:|---:|
| g4 + g23 | 49 | 48 | 1 |
| g44 + g21 | 51 | 45 | 6 |

所以历史能力不能靠直接拼接完整恢复。尤其g44+g21，理论上两个组件一共能覆盖51题，组合后只做对45题。

### 2.3 第一组的判断

如果简单保存历史最佳就能解决大部分问题，我们应该看到三个Seed都稳定提升，而且接近历史能力并集。实际并没有。

因此：简单保存历史最佳确实无法解决大部分问题。

## 三、第二组结果：有效修改换上下文后，收益明显打折

把同一个Caller修改放到不同Planner状态下，比较它相对该状态Initial Caller的新增和回归。

### 3.1 完整56题三轮结果

| Caller修改 | Initial Planner | g4 Planner | g44 Planner | g44保留原始收益 |
|---|---:|---:|---:|---:|
| g21 | 平均+8.00 | 平均+3.00 | 平均+0.33 | 11.1% |
| g23 | 平均+8.00 | 平均+2.00 | 平均+1.33 | 16.7% |
| g32 | 平均+1.33 | 平均+1.00 | 平均+0.33 | 33.3% |

三个修改的趋势一致：

```text
Initial Planner > g4 Planner > g44 Planner
```

换到g44后，它们只保留原始上下文中11%—33%的净收益。

这不等于修改一定会变成负收益。三轮里，g44下的净变化分别是：

```text
g21: -1, +1, +1
g23: -1, +2, +3
g32: -4, +2, +3
```

所以可以看到：**修改效果会明显衰减，而且稳定性下降。**

### 3.2 反过来看Planner修改

同一个Planner修改，换不同Caller以后，收益也不同：

| Planner修改 | Initial Caller | g21 Caller | g23 Caller | g32 Caller |
|---|---:|---:|---:|---:|
| g4 | +11.00 | +6.00 | +5.00 | +10.67 |
| g44 | +9.67 | +2.00 | +3.00 | +8.67 |

例如g44 Planner在Initial Caller下平均能多解决9.67题，换成g21 Caller以后只剩2题。

这说明模块修改不是独立的。Caller状态会改变Planner策略最后能产生多少实际收益。

## 四、三个案例Trace说明了什么

为了避免只看分数，我们选了三个任务，保存完整Plan、工具和参数。

### 4.1 案例1：parallel_63——干净的Caller收益

任务要求求解两条二次方程。

四个策略的Plan都正确覆盖两条方程。区别发生在Caller：

- Initial Caller把`5、6、1`写成字符串`"5"、"6"、"1"`，三轮全部失败；
- g21、g23、g32 Caller都保持整数类型，三轮全部成功。

这个案例可以明确说明：历史Caller学到的数值类型保真能力，确实能迁移到g44 Planner状态。

### 4.2 案例2：parallel_multiple_151——Planner先丢信息，Caller救不回来

任务包括酒店预订、1000美元换欧元、超市下单和光传播时间。

多数运行中，Planner在汇率步骤里只写了USD→EUR，却漏掉`amount=1000`。后续Caller按这个不完整步骤生成参数，自然也没有amount，最终失败。

Initial Caller还有另一条失败路径：Planner给对了1000，但Caller把`apples`改成`apple`。

所以这题不是简单的“历史Caller破坏了能力”，而是Planner信息丢失和Caller参数保真同时存在。

### 4.3 案例3：parallel_multiple_101——同一个Planner也会波动

任务需要四次金融工具调用，其中成交量要分别查Microsoft和Apple。

相同g44 Planner有时生成正确四步，有时只生成三个泛化步骤，漏掉Apple成交量。

因为四个比较策略的Planner文字完全相同，这种Plan差异不能归因给Caller修改，只能说明本地模型即使temperature=0也存在推理波动。

## 五、补充结果：固定Plan后只替换Caller

完成了三个案例的frozen-plan控制。每道题固定现有Trace中`g44 + Initial Caller`第1轮产生的Plan、subgoal和tool sequence，回放时不再调用Planner和Selector，只替换Initial、g21、g23、g32 Caller。共36格，全部有效。

| Caller | 成功数 | 总数 |
|---|---:|---:|
| Initial | 0 | 9 |
| g21 | 3 | 9 |
| g23 | 3 | 9 |
| g32 | 3 | 9 |

结果不是“历史Caller普遍解决了三个案例”，而是三项Caller修改都只在`parallel_63`上稳定成功：Initial把二次方程系数写成字符串，三个历史Caller均保持整数，三轮全部修复。这个收益可以明确归因给Caller。

`parallel_multiple_151`中，固定Plan已经包含`amount=1000`，排除了Planner漏金额的问题；但四个Caller都把`apples`写成`apple`，因此全部失败。这说明三个历史Caller都没有覆盖这类实体复数保真问题。

`parallel_multiple_101`的固定Plan只有三步，缺少Apple成交量调用，四个Caller全部失败。该题说明Planner中间表示一旦缺步，只替换Caller无法恢复。

对应“同一项有效修改换到不同策略状态后是否仍然有效”这个问题，目前的回答是：收益确实依赖当前策略状态。完整迁移实验中，g21、g23、g32放到g44 Planner后，分别只保留原始净收益的11.1%、16.7%和33.3%。这说明历史修改虽然还可能发挥作用，但不能稳定继承原来的收益。frozen-plan案例进一步解释了原因：`parallel_63`证明Caller的数值类型能力在g44状态下仍然有效；`parallel_multiple_151`显示原修改没有覆盖当前出现的实体保真错误；`parallel_multiple_101`则是当前Plan已经缺少必要步骤，Caller没有发挥空间。因此修改能否继续产生收益，取决于当前Agent状态是否提供了与其能力匹配的中间表示和错误条件。

详细结果见`FROZEN_PLAN_CALLER_CASE_RESULT_ZH.md`。

## 六、对应结果数据

- [本周结构化结果汇总](WEEKLY_RESULT_SUMMARY_20261121.json)
- [固定Plan案例详细结果](FROZEN_PLAN_CALLER_CASE_RESULT_ZH.md)
- [固定Plan案例结果数据](frozen_plan_caller_case_results.summary.json)
