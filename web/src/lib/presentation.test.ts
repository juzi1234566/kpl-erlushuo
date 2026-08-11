import assert from "node:assert/strict";
import test from "node:test";
import {
  formatPercentage,
  formatRatioPercent,
  mergeGameNumbers,
  pageForGame,
  resolveSourcePage,
} from "./presentation.ts";

test("百分比按官方字段的真实单位展示", () => {
  assert.equal(formatRatioPercent(0.1339), "13%");
  assert.equal(formatPercentage(80), "80%");
  assert.equal(formatPercentage(92.3077), "92%");
});

test("引用优先使用精确分P，并支持不连续页码", () => {
  assert.equal(resolveSourcePage({ page: 12, game_no: 2 }, 6, [6, 9]), 12);
  assert.equal(pageForGame(2, 6, [6, 9]), 9);
});

test("赛评缺局时仍保留全部官方战绩局", () => {
  assert.deepEqual(mergeGameNumbers([1, 2, 3], [1, 2, 3, 4, 5]), [1, 2, 3, 4, 5]);
});

test("旧预测没有来源字段时不生成猜测链接", () => {
  assert.equal(resolveSourcePage({}, 6), null);
  assert.equal(
    resolveSourcePage({ note: "EDG.M第五局并未选关羽" } as { page?: number }, 49),
    null,
  );
});
