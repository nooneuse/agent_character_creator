// SPDX-License-Identifier: Apache-2.0
// Keep only slot IDs. The latest inventory owns filenames, preview URLs and adoption.
export function candidateLabel(slot) {
  const match = /^candidate_(head|body)_(\d+)$/.exec(slot);
  return match ? (match[1] === "head" ? "头部 " : "身体 ") + match[2] : slot;
}

export function comparisonSlots(available, previous, focus) {
  const kept = previous?.filter(slot => available.includes(slot)) || [];
  if (kept.length) return kept;
  const index = Math.max(0, available.indexOf(focus));
  const start = Math.min(4 * Math.floor(index / 4), Math.max(0, available.length - 4));
  return available.slice(start, start + 4);
}

export function chooseSlot(slots, current, next) {
  if (!next || slots.includes(next)) return slots;
  if (slots.length < 4) return [...slots, next];
  const copy = slots.slice();
  copy[Math.max(0, copy.indexOf(current))] = next;
  return copy;
}

// Only a known import is a batch. Ranges are navigation shortcuts, not provenance.
export function comparisonGroups(candidates, imported = []) {
  const slots = candidates.map(c => c.slot);
  const groups = [];
  const add = (label, members) => {
    if (members.length > 1 && !groups.some(g => g.slots.length === members.length &&
        g.slots.every((slot, i) => slot === members[i]))) {
      groups.push({ label, slots: members });
    }
  };
  add("刚导入", imported.filter(slot => slots.includes(slot)).slice(-4));
  for (let i = 0; i < slots.length; i += 4) {
    const chunk = slots.slice(i, i + 4);
    add(candidateLabel(chunk[0]) + " – " + candidateLabel(chunk.at(-1)), chunk);
  }
  if (slots.length > 4) {
    add("末尾四个", slots.slice(-4));
    const adopted = candidates.filter(c => c.selected).map(c => c.slot);
    if (adopted.length) {
      const others = slots.filter(slot => !adopted.includes(slot));
      add("定稿与末尾候选", [...adopted, ...others.slice(adopted.length - 4)]);
    }
  }
  return groups;
}
