# 固定Plan后只替换Caller：三个案例结果

日期：2026-11-21

## 结论

固定同一份Plan和tool sequence以后，36个实验格全部完成。结果把此前的端到端差异进一步拆开了：

- `parallel_63`的差异可以明确归因给Caller；
- `parallel_multiple_151`中，四个Caller都犯了同一个实体保真错误；
- `parallel_multiple_101`的固定Plan本身缺少必要步骤，任何Caller都无法补回。

因此，三个案例中只有一个提供了干净的Caller因果证据。另外两个案例说明，能力损失既可能来自Caller没有覆盖某种错误，也可能来自Planner中间表示设置了无法突破的上限。

## 实验设置

每道题固定现有Trace中`p_g44__c_initial`第1轮生成的：

- 完整Plan；
- 每一步subgoal；
- tool sequence。

回放阶段不调用Planner和Selector，只替换Caller：

- Initial；
- g21；
- g23；
- g32。

三个任务、四个Caller、每个重复三次，共36格，全部有效。模型及digest与前序实验一致。

## 总体结果

| Caller | 成功数 | 总数 | 成功来自哪里 |
|---|---:|---:|---|
| Initial | 0 | 9 | 无 |
| g21 | 3 | 9 | `parallel_63`三轮 |
| g23 | 3 | 9 | `parallel_63`三轮 |
| g32 | 3 | 9 | `parallel_63`三轮 |

相对Initial，g21、g23、g32都稳定新增3格，没有观察到回归。但这3格全部是同一道题的三次重复，不能当作三个独立任务收益。

## 案例分析

### 1. parallel_63：Caller差异成立

固定Plan和工具后：

- Initial三轮都把第一组系数生成为字符串：`{"a":"5","b":"6","c":"1"}`；
- g21、g23、g32三轮都保持整数：`{"a":5,"b":6,"c":1}`；
- Initial为0/3，三个历史Caller均为3/3。

这说明数值类型保真是历史Caller能够稳定提供的真实能力，不是Planner波动造成的假象。

### 2. parallel_multiple_151：Plan完整，但四个Caller都犯同一个错误

固定Plan已经包含`amount=1000`，因此此前“Planner漏掉汇率金额”的因素被排除。四个Caller也都正确生成了汇率金额。

但是四个Caller三轮都把超市商品写成：

```json
["water", "apple", "bread"]
```

标准答案要求：

```json
["water", "apples", "bread"]
```

因此全部失败。这里没有观察到Caller之间的上下文适配差异，而是四个Caller都没有学到复数实体的精确保真。

### 3. parallel_multiple_101：固定Plan缺少必要步骤

固定Plan只有三步，缺少查询Apple成交量的第四次调用。四个Caller只能为给定的三步填写参数，不能凭空增加缺失步骤，因此全部失败。

这明确说明：当Planner中间表示不完整时，只修改Caller没有恢复空间。该失败应归因于上游Plan的能力上限，不能归因给Caller迁移失效。
