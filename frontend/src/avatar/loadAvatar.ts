// ユーザーの3Dモデル(.vrm/.glb/.gltf/.fbx)を Three.js に読み込む。
// すべてローカル(File)からの読込でネット不要。圧縮(Draco/KTX2)は復号器を同梱しないので
// 明示エラーにして「非圧縮で書き出して」と案内する（CDN取得を絶対に発生させないため）。

import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { FBXLoader } from "three/examples/jsm/loaders/FBXLoader.js";
import { VRMLoaderPlugin, VRMUtils, type VRM } from "@pixiv/three-vrm";
import type { AvatarSource } from "./boneMap";

export interface LoadedAvatar {
  root: THREE.Object3D; // シーンに add するルート
  source: AvatarSource;
  bones: Map<string, THREE.Object3D>; // 骨名 → ノード（マッピング解決・駆動で参照）
  boneNames: string[]; // 手動バインドUIの選択肢
  vrm?: VRM; // VRM のときだけ（スプリングボーン更新・humanoid参照用）
}

/** 圧縮モデルで復号器が無いときに投げる型付きエラー（UIで専用メッセージを出すため）。 */
export class CompressedModelError extends Error {
  constructor() {
    super("このモデルは Draco/KTX2 圧縮されており、オフラインでは読み込めません。非圧縮で書き出してください。");
    this.name = "CompressedModelError";
  }
}

function extOf(name: string): string {
  const i = name.lastIndexOf(".");
  return i >= 0 ? name.slice(i + 1).toLowerCase() : "";
}

/** モデル配下の骨ノードを集める。同名ノードが入れ子で重複する FBX(Mixamo等)対策として、
 * traverse の深さ優先で**最初に出会う＝最も浅い outer ノード**を採用する。outer は運動チェーンの
 * 節点で、これを回すと配下の変形ボーンと下流関節がまとめて FK 追従する（inner=兄弟だと追従しない）。 */
function collectBones(root: THREE.Object3D): Map<string, THREE.Object3D> {
  const map = new Map<string, THREE.Object3D>();
  // 深さ優先(pre-order)。親(outer)を子(inner)より先に訪れるので、shallowest が残る。
  root.traverse((o) => {
    if ((o as THREE.Bone).isBone && o.name && !map.has(o.name)) map.set(o.name, o);
  });
  // Bone が一切無いリグ向けフォールバック: skeleton.bones から拾う。
  if (map.size === 0) {
    root.traverse((o) => {
      const sk = o as THREE.SkinnedMesh;
      if (sk.isSkinnedMesh && sk.skeleton) {
        for (const b of sk.skeleton.bones) if (b.name && !map.has(b.name)) map.set(b.name, b);
      }
    });
  }
  return map;
}

/** モデルを ~1.6m に正規化し、バウンディングボックス中心を原点へ寄せる（プレビューで見やすく）。 */
function normalizePlacement(root: THREE.Object3D): void {
  root.updateMatrixWorld(true);
  const box = new THREE.Box3().setFromObject(root);
  const size = new THREE.Vector3();
  const center = new THREE.Vector3();
  box.getSize(size);
  box.getCenter(center);
  const height = size.y;
  if (height > 1e-4) {
    const s = 1.6 / height;
    root.scale.multiplyScalar(s);
    center.multiplyScalar(s);
  }
  root.position.sub(center); // 中心を原点へ
}

function isCompressionError(err: unknown): boolean {
  const m = (err instanceof Error ? err.message : String(err)).toLowerCase();
  return m.includes("draco") || m.includes("ktx2") || m.includes("meshopt") || m.includes("basis");
}

async function loadGltf(buf: ArrayBuffer | string, wantVrm: boolean): Promise<LoadedAvatar> {
  const loader = new GLTFLoader();
  // DRACO/KTX2 ローダは登録しない＝圧縮ファイルは parse 時に明示エラーになる（CDN取得を防ぐ）。
  if (wantVrm) loader.register((parser) => new VRMLoaderPlugin(parser));
  const gltf = await new Promise<import("three/examples/jsm/loaders/GLTFLoader.js").GLTF>(
    (resolve, reject) => loader.parse(buf, "", resolve, reject),
  );
  const vrm: VRM | undefined = wantVrm ? gltf.userData.vrm : undefined;
  const root = vrm ? vrm.scene : gltf.scene;
  if (vrm) {
    // VRM0.x は VRM1.0 と前後が逆なので向きを揃える。不要なジョイントも掃除。
    VRMUtils.rotateVRM0(vrm);
    VRMUtils.removeUnnecessaryJoints(gltf.scene);
    // 実ボーンを直接回す方式なので、vrm.update() が正規化ボーン→実ボーンの上書きで
    // 姿勢を消さないよう自動コピーを無効化する（springbone/表情の更新は残る）。
    vrm.humanoid.autoUpdateHumanBones = false;
  }
  normalizePlacement(root);
  return {
    root,
    source: wantVrm ? "vrm" : "glb",
    bones: collectBones(root),
    boneNames: [],
    vrm,
  };
}

function loadFbx(buf: ArrayBuffer): LoadedAvatar {
  const loader = new FBXLoader();
  const root = loader.parse(buf, ""); // 同期で Group を返す
  normalizePlacement(root);
  return { root, source: "fbx", bones: collectBones(root), boneNames: [] };
}

/** File を読み込み LoadedAvatar を返す。失敗時は CompressedModelError 等を投げる。 */
export async function loadAvatar(file: File): Promise<LoadedAvatar> {
  const ext = extOf(file.name);
  try {
    let avatar: LoadedAvatar;
    if (ext === "vrm") {
      avatar = await loadGltf(await file.arrayBuffer(), true);
    } else if (ext === "glb") {
      avatar = await loadGltf(await file.arrayBuffer(), false);
    } else if (ext === "gltf") {
      avatar = await loadGltf(await file.text(), false);
    } else if (ext === "fbx") {
      avatar = loadFbx(await file.arrayBuffer());
    } else {
      throw new Error(`未対応の形式です(.${ext})。.vrm / .glb / .fbx に対応しています。`);
    }
    avatar.boneNames = [...avatar.bones.keys()].sort();
    if (avatar.bones.size === 0) {
      throw new Error("このモデルにはスケルトン(骨)が見つかりませんでした。リグ付きモデルを使ってください。");
    }
    return avatar;
  } catch (err) {
    if (isCompressionError(err)) throw new CompressedModelError();
    throw err;
  }
}
