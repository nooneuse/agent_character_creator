// SPDX-License-Identifier: Apache-2.0
// Keep the same selection and preference semantics for new and reopened assemblies.
export function repairOptions(host, options, create) {
  host.replaceChildren();
  host.hidden = !options;
  if (!options) return;
  const add = (parent, tag, text) => {
    const node = document.createElement(tag);
    if (text) node.textContent = text;
    parent.append(node);
    return node;
  };
  const details = add(host, "details");
  add(details, "summary", "Agent 修复附件物理 · 可选");
  add(details, "p", "从这次手调结果另建修复副本，原组装保留。");
  const boxes = options.parts.map(part => {
    const row = add(details, "label");
    const box = add(row, "input");
    box.type = "checkbox";
    box.checked = true;
    box.value = part.name;
    add(row, "b", part.name);
    add(row, "small", part.anchor + " · " + part.chains.length + " 条链");
    return box;
  });
  const pref = add(details, "fieldset");
  add(pref, "legend", "修复偏好");
  const hint = add(details, "p");
  for (const [key, [label, description]] of Object.entries(options.preferences)) {
    const row = add(pref, "label");
    const radio = add(row, "input");
    radio.type = "radio";
    radio.name = host.id + "-preference";
    radio.value = key;
    radio.checked = key === "balanced";
    radio.onchange = () => { hint.textContent = description; };
    if (radio.checked) hint.textContent = description;
    add(row, "span", label);
  }
  const generate = add(details, "button", "生成 Agent 修复任务包");
  generate.className = "primary primary-btn";
  generate.type = "button";
  const selected = () => boxes.filter(b => b.checked).map(b => b.value);
  details.onchange = () => { generate.disabled = !selected().length; };
  generate.onclick = () => create({ parts: selected(), preference: pref.querySelector(":checked").value });
}
