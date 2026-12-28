// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import {budget, trialSummary} from "../web/expression_reduction.js";

test("budget refers to selected parts and preserves the rest of the avatar", () => {
  const info={total:10001,parts:{lid:{before:901,minimum:13},lip:{before:700,minimum:12}}};
  assert.deepEqual(budget(info,["lid","lip"],1281),
    {before:1601,minimum:25,suggested:1281,total:9681,valid:true});
  for(const n of [12,900,901,903,1.5,NaN]) assert.equal(budget(info,["lid"],n).valid,false);
  assert.equal(budget(info,[],0).valid,false);
  assert.equal(budget(info,["lid"],13).valid,true);
  assert.match(trialSummary({before:901,actual:801,total_before:10001,total_after:9901}),/减少 100 面/);
});
