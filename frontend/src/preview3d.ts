// Three.js によるリアルタイム3Dスケルトン表示（手順4）。
// MediaPipe の worldLandmarks（メートル単位の3D点）を関節球＋接続線で描く。
// 厳密な三角測量はサーバーで録画後に行う。ここは「動いてる感」を出す簡易プレビュー。

import * as THREE from "three";
import { POSE_CONNECTIONS } from "./pose";
import type { Landmark } from "./types";
import { coreReady, type BoneMap } from "./avatar/boneMap";
import type { LoadedAvatar } from "./avatar/loadAvatar";
import { Retargeter } from "./avatar/retarget";

const NUM_JOINTS = 33;

export class PreviewSkeleton {
  private renderer: THREE.WebGLRenderer;
  private scene: THREE.Scene;
  private camera: THREE.PerspectiveCamera;
  private joints: THREE.Mesh[] = [];
  private lines: THREE.LineSegments;
  private linePositions: Float32Array;

  // アバター（自分のモデル）。読み込めば棒人間の代わりに表示する。
  private avatar: LoadedAvatar | null = null;
  private retargeter: Retargeter | null = null;
  private avatarEnabled = true; // ON/OFFトグル。OFFなら棒人間に戻す。

  // 簡易オービット（ドラッグで回す）。依存を増やさず最小実装。
  private azimuth = 0.4;
  private elevation = 0.1;
  private radius = 3.2;
  private dragging = false;
  private lastX = 0;
  private lastY = 0;

  constructor(private canvas: HTMLCanvasElement) {
    this.renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
    this.renderer.setPixelRatio(window.devicePixelRatio);

    this.scene = new THREE.Scene();
    this.scene.background = new THREE.Color(0x14161c);

    this.camera = new THREE.PerspectiveCamera(50, 1, 0.01, 100);

    // ライト・床グリッドで空間を分かりやすく
    this.scene.add(new THREE.AmbientLight(0xffffff, 0.8));
    const dir = new THREE.DirectionalLight(0xffffff, 0.6);
    dir.position.set(2, 4, 3);
    this.scene.add(dir);
    const grid = new THREE.GridHelper(4, 8, 0x335577, 0x223344);
    grid.position.y = -1.0;
    this.scene.add(grid);

    // 関節球
    const sphereGeo = new THREE.SphereGeometry(0.025, 12, 12);
    const sphereMat = new THREE.MeshStandardMaterial({ color: 0x4fc3f7 });
    for (let i = 0; i < NUM_JOINTS; i++) {
      const m = new THREE.Mesh(sphereGeo, sphereMat);
      m.visible = false;
      this.joints.push(m);
      this.scene.add(m);
    }

    // 接続線
    this.linePositions = new Float32Array(POSE_CONNECTIONS.length * 2 * 3);
    const lineGeo = new THREE.BufferGeometry();
    lineGeo.setAttribute("position", new THREE.BufferAttribute(this.linePositions, 3));
    const lineMat = new THREE.LineBasicMaterial({ color: 0xff7043 });
    this.lines = new THREE.LineSegments(lineGeo, lineMat);
    this.lines.frustumCulled = false;
    this.scene.add(this.lines);

    this.attachPointer();
    this.resize();
    window.addEventListener("resize", () => this.resize());
    this.updateCamera();
  }

  private attachPointer(): void {
    this.canvas.addEventListener("pointerdown", (e) => {
      this.dragging = true;
      this.lastX = e.clientX;
      this.lastY = e.clientY;
    });
    window.addEventListener("pointerup", () => (this.dragging = false));
    window.addEventListener("pointermove", (e) => {
      if (!this.dragging) return;
      this.azimuth -= (e.clientX - this.lastX) * 0.01;
      this.elevation = Math.max(
        -1.3,
        Math.min(1.3, this.elevation + (e.clientY - this.lastY) * 0.01),
      );
      this.lastX = e.clientX;
      this.lastY = e.clientY;
      this.updateCamera();
    });
    this.canvas.addEventListener("wheel", (e) => {
      e.preventDefault();
      this.radius = Math.max(1.0, Math.min(8.0, this.radius + e.deltaY * 0.002));
      this.updateCamera();
    });
  }

  private updateCamera(): void {
    const ce = Math.cos(this.elevation);
    this.camera.position.set(
      this.radius * ce * Math.sin(this.azimuth),
      this.radius * Math.sin(this.elevation),
      this.radius * ce * Math.cos(this.azimuth),
    );
    this.camera.lookAt(0, 0, 0);
  }

  private resize(): void {
    const w = this.canvas.clientWidth || 480;
    const h = this.canvas.clientHeight || 360;
    this.renderer.setSize(w, h, false);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
  }

  /** アバターを差し替える（null で棒人間に戻す）。coverage 不足なら棒人間のまま。 */
  setAvatar(avatar: LoadedAvatar | null, map: BoneMap | null): void {
    if (this.avatar) {
      this.scene.remove(this.avatar.root);
      disposeObject(this.avatar.root);
    }
    this.avatar = avatar;
    this.retargeter = null;
    if (avatar && map && coreReady(map)) {
      this.scene.add(avatar.root);
      this.retargeter = new Retargeter(avatar, map);
    }
  }

  /** 手動バインド変更などでモデルは保持したまま対応表だけ差し替える（モデルを破棄しない）。 */
  updateAvatarMap(map: BoneMap): void {
    if (!this.avatar) return;
    this.retargeter = coreReady(map) ? new Retargeter(this.avatar, map) : null;
  }

  /** アバター表示の ON/OFF（OFFで棒人間プレビューに戻す）。 */
  setAvatarEnabled(on: boolean): void {
    this.avatarEnabled = on;
  }

  /** 現在アバターを描画しているか（呼び出し側のステータス表示用）。 */
  isAvatarActive(): boolean {
    return Boolean(this.avatarEnabled && this.retargeter && this.avatar);
  }

  private setStickVisible(on: boolean): void {
    this.lines.visible = on;
    if (!on) for (const m of this.joints) m.visible = false;
  }

  /** worldLandmarks（x右,y下,z手前負）を受け取り、y/zを反転して立たせて表示する。 */
  update(landmarks: Landmark[]): void {
    // アバターが有効なら棒人間の代わりにモデルを駆動する。
    if (this.isAvatarActive() && this.avatar && this.retargeter) {
      this.avatar.root.visible = true;
      this.setStickVisible(false);
      this.retargeter.apply(landmarks);
      return;
    }
    if (this.avatar) this.avatar.root.visible = false;
    this.lines.visible = true;

    const has = landmarks.length >= NUM_JOINTS;
    for (let i = 0; i < NUM_JOINTS; i++) {
      const m = this.joints[i];
      if (!has) {
        m.visible = false;
        continue;
      }
      const l = landmarks[i];
      const visible = (l.visibility ?? 1) > 0.3;
      m.visible = visible;
      m.position.set(l.x, -l.y, -l.z); // y下→上、z奥行きを反転
    }

    // 接続線を更新
    let o = 0;
    for (const c of POSE_CONNECTIONS) {
      const a = has ? landmarks[c.start] : null;
      const b = has ? landmarks[c.end] : null;
      if (a && b) {
        this.linePositions[o++] = a.x;
        this.linePositions[o++] = -a.y;
        this.linePositions[o++] = -a.z;
        this.linePositions[o++] = b.x;
        this.linePositions[o++] = -b.y;
        this.linePositions[o++] = -b.z;
      } else {
        for (let k = 0; k < 6; k++) this.linePositions[o++] = 0;
      }
    }
    this.lines.geometry.attributes.position.needsUpdate = true;
  }

  render(): void {
    this.renderer.render(this.scene, this.camera);
  }
}

/** モデル差し替え時に GPU リソースを解放する（再読込でのリークを防ぐ）。 */
function disposeObject(root: THREE.Object3D): void {
  root.traverse((o) => {
    const mesh = o as THREE.Mesh;
    if (mesh.geometry) mesh.geometry.dispose();
    const mat = mesh.material;
    if (Array.isArray(mat)) mat.forEach((m) => m.dispose());
    else if (mat) (mat as THREE.Material).dispose();
  });
}
