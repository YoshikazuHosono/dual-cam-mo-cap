// ライブFK転写: MediaPipe worldLandmarks(33点) から各骨の回転を毎フレーム計算し、
// 読み込んだモデルの骨を回す。録画前の「自分のキャラで動きを予行確認する」ための簡易プレビュー
// （厳密さより安定＝破綻しないことを優先）。数理は server/scripts/build_fbx.py のFK向き合わせに準拠:
//   各骨の rest 方向 r0 を、撮影方向 d へ最小回転(swing)させて世界姿勢を作り、ローカルへ変換する。
//   half-sphere 連続化(符号合わせ)も build_fbx.py と同じ（360°ヨーでの180°ポップ防止）。

import * as THREE from "three";
import {
  ALL_JOINT_NAMES,
  HUMANOID_BONES,
  childBoneOf,
  humanoidBone,
  type BoneMap,
} from "./boneMap";
import type { LoadedAvatar } from "./loadAvatar";
import type { Landmark } from "../types";

const VIS_MIN = 0.3; // この可視度未満の関節は使わない（前フレーム維持）
const EPS = 1e-6;

const jidx: Record<string, number> = {};
ALL_JOINT_NAMES.forEach((n, i) => (jidx[n] = i));

interface RestData {
  node: THREE.Object3D;
  r0: THREE.Vector3; // rest での「骨→子骨」方向（世界）
  restWorldQuat0: THREE.Quaternion; // rest での骨の世界クォータニオン
}

export class Retargeter {
  private order: string[] = [];
  private rest = new Map<string, RestData>();
  private prev = new Map<string, THREE.Quaternion>();
  private vrm: LoadedAvatar["vrm"];

  // 使い回しテンポラリ（毎フレームのGC圧を避ける）
  private _pq = new THREE.Quaternion();
  private _delta = new THREE.Quaternion();
  private _world = new THREE.Quaternion();
  private _local = new THREE.Quaternion();
  private _d = new THREE.Vector3();
  private _a = new THREE.Vector3();

  constructor(private avatar: LoadedAvatar, private map: BoneMap) {
    this.vrm = avatar.vrm;
    this.bind();
  }

  /** rest 姿勢から各駆動骨の基準（方向・世界回転）を取得する。 */
  private bind(): void {
    this.avatar.root.updateMatrixWorld(true);
    this.order = [];
    this.rest.clear();
    this.prev.clear();
    for (const def of HUMANOID_BONES) {
      const name = def.name;
      // 末端骨(手/足/頭)は駆動せず親に追従(FK)させる。
      // 理由: MediaPipe Pose は指/つま先/鼻方向の検出が弱く、その向きで末端を駆動すると
      // 向きデータがほぼ一定→末端が世界座標で固定され、親が動いても置いてけぼりになる。
      // 親に追従させる方が自然（手は前腕に、足はすねに付いて動く）。
      const childName = childBoneOf(name);
      if (!childName) continue;
      const node = this.nodeOf(name);
      const child = this.nodeOf(childName);
      if (!node || !child) continue;
      const r0 = child.getWorldPosition(new THREE.Vector3()).sub(node.getWorldPosition(this._a));
      if (r0.length() < EPS) continue;
      r0.normalize();
      const restWorldQuat0 = node.getWorldQuaternion(new THREE.Quaternion());
      this.rest.set(name, { node, r0, restWorldQuat0 });
      this.order.push(name);
    }
  }

  private nodeOf(humanoidName: string): THREE.Object3D | null {
    const boneName = this.map.bindings[humanoidName];
    return boneName ? this.avatar.bones.get(boneName) ?? null : null;
  }

  /** worldLandmarks を受け、合成関節込みの世界位置と可視フラグを作る（プレビュー空間 x,-y,-z）。 */
  private buildJoints(lms: Landmark[]): { pos: THREE.Vector3[]; ok: boolean[] } {
    const n = ALL_JOINT_NAMES.length;
    const pos: THREE.Vector3[] = new Array(n);
    const ok: boolean[] = new Array(n).fill(false);
    const has = lms.length >= 33;
    for (let i = 0; i < 33; i++) {
      if (has) {
        const l = lms[i];
        pos[i] = new THREE.Vector3(l.x, -l.y, -l.z); // preview3d と同じ立たせ方
        ok[i] = (l.visibility ?? 1) > VIS_MIN;
      } else {
        pos[i] = new THREE.Vector3();
      }
    }
    const mid = (ia: number, ib: number, out: THREE.Vector3): boolean => {
      out.copy(pos[ia]).add(pos[ib]).multiplyScalar(0.5);
      return ok[ia] && ok[ib];
    };
    const I = (name: string) => jidx[name];
    const hips = new THREE.Vector3();
    const neck = new THREE.Vector3();
    const okHips = mid(I("left_hip"), I("right_hip"), hips);
    const okNeck = mid(I("left_shoulder"), I("right_shoulder"), neck);
    const head = new THREE.Vector3();
    const okHead = mid(I("left_ear"), I("right_ear"), head);
    const spine = neck.clone().sub(hips).multiplyScalar(1 / 3).add(hips);
    const chest = neck.clone().sub(hips).multiplyScalar(2 / 3).add(hips);
    pos[I("hips")] = hips;
    ok[I("hips")] = okHips;
    pos[I("neck")] = neck;
    ok[I("neck")] = okNeck;
    pos[I("spine")] = spine;
    ok[I("spine")] = okHips && okNeck;
    pos[I("chest")] = chest;
    ok[I("chest")] = okHips && okNeck;
    pos[I("head")] = head;
    ok[I("head")] = okHead;
    return { pos, ok };
  }

  /** 1フレーム適用。landmarks が空/未検出ならアバターは前フレーム姿勢を維持。 */
  apply(landmarks: Landmark[], dt = 1 / 30): void {
    if (landmarks.length >= 33) {
      const { pos, ok } = this.buildJoints(landmarks);
      this.avatar.root.updateMatrixWorld(true);
      for (const name of this.order) {
        const rd = this.rest.get(name);
        const def = humanoidBone(name);
        if (!rd || !def) continue;
        const hi = jidx[def.headJoint];
        const ti = jidx[def.tailJoint];
        if (!ok[hi] || !ok[ti]) continue; // 可視度不足は前回維持
        this._d.copy(pos[ti]).sub(pos[hi]);
        if (this._d.length() < EPS) continue;
        this._d.normalize();

        // rest 方向 r0 を撮影方向 d へ最小回転(swing) → 世界姿勢 → 親基準のローカルへ。
        this._delta.setFromUnitVectors(rd.r0, this._d);
        this._world.copy(this._delta).multiply(rd.restWorldQuat0);
        const parent = rd.node.parent;
        if (parent) {
          parent.updateWorldMatrix(true, false); // 既に処理済みの上位骨の今フレーム回転を反映
          parent.getWorldQuaternion(this._pq);
          this._local.copy(this._pq).invert().multiply(this._world);
        } else {
          this._local.copy(this._world);
        }
        // half-sphere 連続化: 前フレームと反対半球なら符号反転（180°ポップ防止）。
        const prev = this.prev.get(name);
        if (prev && this._local.dot(prev) < 0) {
          this._local.set(-this._local.x, -this._local.y, -this._local.z, -this._local.w);
        }
        rd.node.quaternion.copy(this._local);
        rd.node.updateWorldMatrix(false, false);
        (this.prev.get(name) ?? this.prev.set(name, new THREE.Quaternion()).get(name)!).copy(
          this._local,
        );
      }
    }
    // VRM はスプリングボーン(髪/服の揺れ)・表情更新があるので毎フレーム回す。
    this.vrm?.update(dt);
  }
}
