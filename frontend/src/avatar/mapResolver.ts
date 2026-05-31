// 「人体骨 → モデル実骨名」の対応(BoneMap)を段階的に解決する。
// 1) VRM: 規格の humanoid 定義から自動（ほぼ100%）。
// 2) GLB/FBX: 命名ヒューリスティック（Mixamo/Unity/Rigify/汎用シノニム）。
// 残った骨は手動バインドUI(bindUI)で補い、コア骨が揃わなければ呼び出し側が棒人間へフォールバックする。

import {
  HUMANOID_BONES,
  VRM_TO_HUMANOID,
  computeCoverage,
  type BoneMap,
} from "./boneMap";
import type { LoadedAvatar } from "./loadAvatar";
import type { VRMHumanBoneName } from "@pixiv/three-vrm";

/** 骨名を比較用に正規化: 小文字化・mixamorigプレフィクス除去・英数字以外を除去。 */
function normalize(s: string): string {
  return s
    .toLowerCase()
    .replace(/^mixamorig[:_]?/, "")
    .replace(/[^a-z0-9]/g, "");
}

// 人体骨名 → 正規化済みエイリアス候補。Mixamo / Unity / Rigify / 一般的な命名を網羅。
// 例: "upper_arm.L"→"upperarml", "mixamorig:LeftArm"→"leftarm", "LeftArm"→"leftarm"。
const ALIASES: Record<string, string[]> = {
  Hips: ["hips", "hip", "pelvis"],
  Spine: ["spine", "spine0", "spine01", "spine001"],
  Chest: ["chest", "spine1", "spine2", "spine02", "spine002", "spine003", "upperchest"],
  Neck: ["neck"],
  Head: ["head"],
  LeftShoulder: ["leftshoulder", "shoulderl", "leftclavicle", "claviclel", "leftcollar", "lshoulder"],
  LeftUpperArm: ["leftupperarm", "leftarm", "upperarml", "uparml", "arml", "lupperarm"],
  LeftLowerArm: ["leftlowerarm", "leftforearm", "forearml", "lowerarml", "lforearm"],
  LeftHand: ["lefthand", "handl", "lhand"],
  RightShoulder: ["rightshoulder", "shoulderr", "rightclavicle", "clavicler", "rightcollar", "rshoulder"],
  RightUpperArm: ["rightupperarm", "rightarm", "upperarmr", "uparmr", "armr", "rupperarm"],
  RightLowerArm: ["rightlowerarm", "rightforearm", "forearmr", "lowerarmr", "rforearm"],
  RightHand: ["righthand", "handr", "rhand"],
  LeftUpperLeg: ["leftupperleg", "leftupleg", "thighl", "upperlegl", "lupleg", "leftthigh"],
  LeftLowerLeg: ["leftlowerleg", "leftleg", "shinl", "calfl", "lowerlegl", "leftshin", "leftcalf"],
  LeftFoot: ["leftfoot", "footl", "lfoot"],
  RightUpperLeg: ["rightupperleg", "rightupleg", "thighr", "upperlegr", "rupleg", "rightthigh"],
  RightLowerLeg: ["rightlowerleg", "rightleg", "shinr", "calfr", "lowerlegr", "rightshin", "rightcalf"],
  RightFoot: ["rightfoot", "footr", "rfoot"],
};

function emptyBindings(): Record<string, string | null> {
  const b: Record<string, string | null> = {};
  for (const def of HUMANOID_BONES) b[def.name] = null;
  return b;
}

/** VRM の humanoid 定義から自動マップ（生のボーンノード名を採用）。 */
function resolveVrm(avatar: LoadedAvatar): Record<string, string | null> {
  const bindings = emptyBindings();
  const vrm = avatar.vrm;
  if (!vrm) return bindings;
  for (const [vrmName, ourName] of Object.entries(VRM_TO_HUMANOID)) {
    const node = vrm.humanoid.getRawBoneNode(vrmName as VRMHumanBoneName);
    if (node && node.name) bindings[ourName] = node.name;
  }
  // chest が無いモデルは upperChest を Chest に回す。
  if (!bindings.Chest) {
    const uc = vrm.humanoid.getRawBoneNode("upperChest" as VRMHumanBoneName);
    if (uc && uc.name) bindings.Chest = uc.name;
  }
  return bindings;
}

/** raw 骨名から左右を判定する（"_L_"/" L "/"left"/"lShldr" 等の接頭辞も拾う）。 */
function detectSide(raw: string): "Left" | "Right" | null {
  const r = raw.toLowerCase();
  if (/(^|[^a-z])left([^a-z]|$)/.test(r) || /(^|[._\- ])l([._\- ]|$)/.test(r)) return "Left";
  if (/(^|[^a-z])right([^a-z]|$)/.test(r) || /(^|[._\- ])r([._\- ]|$)/.test(r)) return "Right";
  if (/^l[A-Z]/.test(raw)) return "Left"; // DAZ "lShldr" 等
  if (/^r[A-Z]/.test(raw)) return "Right";
  return null;
}

// 部位キーワード（正規化名に含まれていれば）→ 左右なしのベース骨名。順序が重要:
// "forearm" を "arm" より先に、"upperleg" を "leg" 系より先に判定する。
const PART_KEYWORDS: [string, string][] = [
  ["forearm", "LowerArm"],
  ["lowerarm", "LowerArm"],
  ["upperarm", "UpperArm"],
  ["uparm", "UpperArm"],
  ["shoulder", "Shoulder"],
  ["clavicle", "Shoulder"],
  ["collar", "Shoulder"],
  ["shldr", "Shoulder"],
  ["hand", "Hand"],
  ["arm", "UpperArm"], // forearm/upperarm の後なので素の arm = 上腕
  ["upperleg", "UpperLeg"],
  ["upleg", "UpperLeg"],
  ["thigh", "UpperLeg"],
  ["lowerleg", "LowerLeg"],
  ["calf", "LowerLeg"],
  ["shin", "LowerLeg"],
  ["foot", "Foot"],
  ["ankle", "Foot"],
];

// 体幹（左右なし）の部位キーワード → 人体骨名。
const CENTER_KEYWORDS: [string, string][] = [
  ["pelvis", "Hips"],
  ["hips", "Hips"],
  ["hip", "Hips"],
  ["upperchest", "Chest"],
  ["chest", "Chest"],
  ["neck", "Neck"],
  ["head", "Head"],
];

/** 命名ヒューリスティックでマップ（GLB/FBX）。1段目=完全一致, 2段目=左右+部位の部分一致。 */
function resolveByName(boneNames: string[]): Record<string, string | null> {
  const bindings = emptyBindings();
  const usedRaw = new Set<string>();

  // 1段目: 正規化名がエイリアスと完全一致（最も確実）。
  const normToRaw = new Map<string, string>();
  for (const raw of boneNames) {
    const n = normalize(raw);
    if (!normToRaw.has(n)) normToRaw.set(n, raw);
  }
  for (const def of HUMANOID_BONES) {
    for (const alias of ALIASES[def.name] ?? []) {
      const raw = normToRaw.get(alias);
      if (raw && !usedRaw.has(raw)) {
        bindings[def.name] = raw;
        usedRaw.add(raw);
        break;
      }
    }
  }

  // 2段目: まだ空のスロットを、左右(raw)＋部位キーワード(部分一致)で埋める。
  // 接頭辞付き命名(VRoid "J_Bip_L_UpperArm" / CC "CC_Base_L_Upperarm" / Biped "Bip01 L UpperArm")を拾う。
  const assign = (humanoidName: string, raw: string): void => {
    if (!bindings[humanoidName] && !usedRaw.has(raw)) {
      bindings[humanoidName] = raw;
      usedRaw.add(raw);
    }
  };
  // 指/つま先/ねじれ補助/顔まわり等のサブ骨は2段目の部分一致で誤爆しやすいので除外。
  const SKIP = /(thumb|index|middle|ring|pinky|finger|twist|roll|toe|end|tip|eye|jaw|tongue|breast|tail)/;
  for (const raw of boneNames) {
    if (usedRaw.has(raw)) continue;
    const n = normalize(raw);
    if (SKIP.test(n)) continue;
    const side = detectSide(raw);
    if (side) {
      for (const [kw, base] of PART_KEYWORDS) {
        if (n.includes(kw)) {
          assign(`${side}${base}`, raw);
          break;
        }
      }
    } else {
      for (const [kw, name] of CENTER_KEYWORDS) {
        if (n.includes(kw)) {
          assign(name, raw);
          break;
        }
      }
    }
  }
  return bindings;
}

/** モデルから初期 BoneMap を解決する。 */
export function resolveBoneMap(avatar: LoadedAvatar): BoneMap {
  const bindings =
    avatar.source === "vrm" ? resolveVrm(avatar) : resolveByName(avatar.boneNames);
  return { bindings, source: avatar.source, coverage: computeCoverage(bindings) };
}

/** 手動バインド変更後などに coverage を再計算した新しい BoneMap を返す。 */
export function withCoverage(map: BoneMap): BoneMap {
  return { ...map, coverage: computeCoverage(map.bindings) };
}
