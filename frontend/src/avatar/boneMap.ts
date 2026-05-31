// アバター転写の共有データ（サーバー server/app/core/skeleton.py・humanoid.py と一致させること）。
// ブラウザのライブプレビューと（将来の）Blender焼き込み出力が、この「人体骨 → モデル骨名」の
// 対応表(BoneMap)を共通の契約として使う。

// MediaPipe Pose の33ランドマーク名（インデックス順。skeleton.py MEDIAPIPE_POSE_NAMES と同一）
export const MEDIAPIPE_POSE_NAMES = [
  "nose",
  "left_eye_inner",
  "left_eye",
  "left_eye_outer",
  "right_eye_inner",
  "right_eye",
  "right_eye_outer",
  "left_ear",
  "right_ear",
  "mouth_left",
  "mouth_right",
  "left_shoulder",
  "right_shoulder",
  "left_elbow",
  "right_elbow",
  "left_wrist",
  "right_wrist",
  "left_pinky",
  "right_pinky",
  "left_index",
  "right_index",
  "left_thumb",
  "right_thumb",
  "left_hip",
  "right_hip",
  "left_knee",
  "right_knee",
  "left_ankle",
  "right_ankle",
  "left_heel",
  "right_heel",
  "left_foot_index",
  "right_foot_index",
] as const;

// 中点などから合成する関節（MediaPipeに直接の点が無い体幹）。skeleton.py SYNTHESIZED_NAMES と同一。
export const SYNTHESIZED_NAMES = ["hips", "spine", "chest", "neck", "head"] as const;

// 全関節名（33 + 合成5）。retarget の points 配列はこの順に並ぶ。
export const ALL_JOINT_NAMES: string[] = [...MEDIAPIPE_POSE_NAMES, ...SYNTHESIZED_NAMES];

export interface HumanoidBoneDef {
  name: string; // Unity Humanoid 骨名（BoneMap のキー）
  headJoint: string; // 骨の始点となる関節名
  tailJoint: string; // 骨の終点となる関節名（向きを決める）
  parent: string | null;
  group: "up" | "arm" | "leg" | "foot";
}

// humanoid.py HUMANOID_BONES の TS 移植（19本・順序＝親→子）。
export const HUMANOID_BONES: HumanoidBoneDef[] = [
  { name: "Hips", headJoint: "hips", tailJoint: "spine", parent: null, group: "up" },
  { name: "Spine", headJoint: "spine", tailJoint: "chest", parent: "Hips", group: "up" },
  { name: "Chest", headJoint: "chest", tailJoint: "neck", parent: "Spine", group: "up" },
  { name: "Neck", headJoint: "neck", tailJoint: "head", parent: "Chest", group: "up" },
  { name: "Head", headJoint: "head", tailJoint: "nose", parent: "Neck", group: "up" },
  { name: "LeftShoulder", headJoint: "chest", tailJoint: "left_shoulder", parent: "Chest", group: "arm" },
  { name: "LeftUpperArm", headJoint: "left_shoulder", tailJoint: "left_elbow", parent: "LeftShoulder", group: "arm" },
  { name: "LeftLowerArm", headJoint: "left_elbow", tailJoint: "left_wrist", parent: "LeftUpperArm", group: "arm" },
  { name: "LeftHand", headJoint: "left_wrist", tailJoint: "left_index", parent: "LeftLowerArm", group: "arm" },
  { name: "RightShoulder", headJoint: "chest", tailJoint: "right_shoulder", parent: "Chest", group: "arm" },
  { name: "RightUpperArm", headJoint: "right_shoulder", tailJoint: "right_elbow", parent: "RightShoulder", group: "arm" },
  { name: "RightLowerArm", headJoint: "right_elbow", tailJoint: "right_wrist", parent: "RightUpperArm", group: "arm" },
  { name: "RightHand", headJoint: "right_wrist", tailJoint: "right_index", parent: "RightLowerArm", group: "arm" },
  { name: "LeftUpperLeg", headJoint: "left_hip", tailJoint: "left_knee", parent: "Hips", group: "leg" },
  { name: "LeftLowerLeg", headJoint: "left_knee", tailJoint: "left_ankle", parent: "LeftUpperLeg", group: "leg" },
  { name: "LeftFoot", headJoint: "left_ankle", tailJoint: "left_foot_index", parent: "LeftLowerLeg", group: "foot" },
  { name: "RightUpperLeg", headJoint: "right_hip", tailJoint: "right_knee", parent: "Hips", group: "leg" },
  { name: "RightLowerLeg", headJoint: "right_knee", tailJoint: "right_ankle", parent: "RightUpperLeg", group: "leg" },
  { name: "RightFoot", headJoint: "right_ankle", tailJoint: "right_foot_index", parent: "RightLowerLeg", group: "foot" },
];

export const HEAD_BONE = "Head";

export type AvatarSource = "vrm" | "glb" | "fbx";

/** 人体骨名 → モデル実骨名（null=未対応）。ブラウザ駆動とサーバー焼き込みで共有する。 */
export interface BoneMap {
  bindings: Record<string, string | null>;
  source: AvatarSource;
  coverage: number; // 0..1。マップ済み骨 / 全19本
}

const BY_NAME = new Map(HUMANOID_BONES.map((b) => [b.name, b]));

/**
 * 各骨の「尻尾側の子骨」を返す。ライブ転写では、骨Bの rest 方向を
 * 「Bの子骨ノードの位置 − Bノードの位置」から取るため、tail を担う子が要る。
 * 子= 親がBで、その headJoint が B の tailJoint に一致する骨（体幹の分岐でも一意に決まる）。
 * 末端骨（Head/Hand/Foot）は子が無いので null（＝回転を当てずrest維持）。
 */
const CHILD_OF = new Map<string, string | null>();
for (const b of HUMANOID_BONES) {
  const child = HUMANOID_BONES.find((c) => c.parent === b.name && c.headJoint === b.tailJoint);
  CHILD_OF.set(b.name, child ? child.name : null);
}

export function childBoneOf(name: string): string | null {
  return CHILD_OF.get(name) ?? null;
}

export function humanoidBone(name: string): HumanoidBoneDef | undefined {
  return BY_NAME.get(name);
}

// VRM humanoid 標準ボーン名 → 本プロジェクトの骨名。VRM はここが規格で決まっているので自動対応がタダ。
// （upperChest は chest が無いモデルのときだけ Chest に回す＝resolver 側で処理）
export const VRM_TO_HUMANOID: Record<string, string> = {
  hips: "Hips",
  spine: "Spine",
  chest: "Chest",
  neck: "Neck",
  head: "Head",
  leftShoulder: "LeftShoulder",
  leftUpperArm: "LeftUpperArm",
  leftLowerArm: "LeftLowerArm",
  leftHand: "LeftHand",
  rightShoulder: "RightShoulder",
  rightUpperArm: "RightUpperArm",
  rightLowerArm: "RightLowerArm",
  rightHand: "RightHand",
  leftUpperLeg: "LeftUpperLeg",
  leftLowerLeg: "LeftLowerLeg",
  leftFoot: "LeftFoot",
  rightUpperLeg: "RightUpperLeg",
  rightLowerLeg: "RightLowerLeg",
  rightFoot: "RightFoot",
};

// フォールバック判定の最低限の骨。これらが「駆動可能」でなければ棒人間に戻す。
const CORE_BONES = ["Hips", "LeftUpperArm", "RightUpperArm", "LeftUpperLeg", "RightUpperLeg"];

/** 骨Bが実際に駆動できるか（B自身とその子骨が共にマップ済み）。 */
export function isDrivable(map: BoneMap, name: string): boolean {
  if (!map.bindings[name]) return false;
  const child = childBoneOf(name);
  if (child === null) return false; // 末端骨は方向を当てない
  return Boolean(map.bindings[child]);
}

/** ライブ転写で回す骨の一覧（親→子順を維持）。 */
export function drivableBones(map: BoneMap): string[] {
  return HUMANOID_BONES.filter((b) => isDrivable(map, b.name)).map((b) => b.name);
}

/** 最低限のコア骨が駆動可能か。false ならアバターを諦めて棒人間にフォールバックする。 */
export function coreReady(map: BoneMap): boolean {
  return CORE_BONES.every((n) => isDrivable(map, n));
}

/** マップ済み骨数 / 19 を coverage として算出。 */
export function computeCoverage(bindings: Record<string, string | null>): number {
  const n = HUMANOID_BONES.filter((b) => Boolean(bindings[b.name])).length;
  return n / HUMANOID_BONES.length;
}
