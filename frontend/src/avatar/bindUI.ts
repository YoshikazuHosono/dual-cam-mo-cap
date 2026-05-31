// 手動バインドUI: 自動で当たらなかった骨を、モデルの骨名ドロップダウンで人手で紐づける。
// プロジェクトの「凝らない」方針に合わせ、19本ぶんの <select> を並べるだけの最小実装。
// 各行に ✅/⬜ で対応状況を出し、上部に「対応済み X/19」と「検出した骨 N個」を表示する。

import { HUMANOID_BONES, type BoneMap } from "./boneMap";
import { withCoverage } from "./mapResolver";
import type { LoadedAvatar } from "./loadAvatar";

const NONE = "__none__";

/**
 * バインドパネルを container に構築する。変更があるたび onChange(新BoneMap) を呼ぶ。
 */
export function buildBindPanel(
  container: HTMLElement,
  avatar: LoadedAvatar,
  map: BoneMap,
  onChange: (next: BoneMap) => void,
): void {
  let current = map;
  container.innerHTML = "";

  const intro = document.createElement("p");
  intro.className = "hint";
  intro.textContent =
    `モデルから検出した骨: ${avatar.boneNames.length}個（下のプルダウンの選択肢がモデルの実際の骨名です）。` +
    `自動で当たらない骨は、ここで割り当ててください（VRM はほぼ自動）。`;
  container.appendChild(intro);

  const countEl = document.createElement("p");
  countEl.className = "bind-count";
  container.appendChild(countEl);

  const grid = document.createElement("div");
  grid.className = "bind-grid";
  container.appendChild(grid);

  const icons = new Map<string, HTMLSpanElement>();
  const rows = new Map<string, HTMLElement>();

  for (const def of HUMANOID_BONES) {
    const row = document.createElement("label");
    row.className = "bind-row";

    const icon = document.createElement("span");
    icon.className = "bind-icon";

    const cap = document.createElement("span");
    cap.className = "bind-name";
    cap.textContent = def.name;

    const sel = document.createElement("select");
    const optNone = document.createElement("option");
    optNone.value = NONE;
    optNone.textContent = "（なし）";
    sel.appendChild(optNone);
    for (const bn of avatar.boneNames) {
      const o = document.createElement("option");
      o.value = bn;
      o.textContent = bn;
      sel.appendChild(o);
    }
    sel.value = current.bindings[def.name] ?? NONE;
    sel.addEventListener("change", () => {
      current = withCoverage({
        ...current,
        bindings: { ...current.bindings, [def.name]: sel.value === NONE ? null : sel.value },
      });
      paintRow(def.name, sel.value !== NONE);
      updateCount();
      onChange(current);
    });

    icons.set(def.name, icon);
    rows.set(def.name, row);
    row.appendChild(icon);
    row.appendChild(cap);
    row.appendChild(sel);
    grid.appendChild(row);
    paintRow(def.name, sel.value !== NONE);
  }
  updateCount();

  function paintRow(name: string, mapped: boolean): void {
    const icon = icons.get(name);
    const row = rows.get(name);
    if (icon) icon.textContent = mapped ? "✅" : "⬜";
    if (row) row.classList.toggle("unmapped", !mapped);
  }

  function updateCount(): void {
    const n = HUMANOID_BONES.filter((b) => Boolean(current.bindings[b.name])).length;
    countEl.textContent = `対応済み: ${n} / ${HUMANOID_BONES.length}`;
    countEl.classList.toggle("warn", n < HUMANOID_BONES.length);
  }
}
