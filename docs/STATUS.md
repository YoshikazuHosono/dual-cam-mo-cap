# DualCam MoCap — 開発ステータス

このファイルは「次に何をやるか」を一覧する作業用メモ。
完了済みの実装詳細は git 履歴を参照（コア・E2E・オフライン化・精度の土台は実装/検証済み）。

最終更新: 2026-06-01

## サマリ（現状）

**エンドツーエンドで実機動作を確認済み。** 2台のWebカメラ → MediaPipe検出 → ブラウザ内
ステレオキャリブ → サーバー三角測量 → **Unity Humanoid 対応 FBX** 出力 → Unity の標準
Humanoid リターゲットで Mixamo X-bot に適用 → **録画どおり動くことをユーザーが確認**。

- 実機キャリブ達成: 再投影誤差 **RMS = 0.344px**（目安 <1.0）。
- 出力FBX: **T-poseバインド＋Humanoid骨名＋FK回転**（Unity Humanoid が自動マップ）。
- 自動テスト **32本グリーン**（三角測量・One Euro・スパイク除去・キャリブ数理・スケルトン・前傾レベリング・床接地・T-pose・HTTP E2E・FBX・キャラ焼き込み）。
- 精度の土台（前傾レベリング／One Euro／360°緩和／床接地／head追従）・キャリブUX・プレビューUX・出力ファイルUX・オフライン化・カメラ設置ガイドは実装済み。
- **2026-05-31 実機確認: 前傾レベリング・床接地・キャリブのソロ撮影体験は OK。** 残るは回転モーション時の頭の暴れ（下記）。

---

## 残タスク

### 頭のグワングワン（head 追従の暴れ）— 対応済・実機確認待ち
- 🔧 **回転モーションで頭が過敏に揺れる** → **head 方向に平滑を追加**（2026-05-31）。原因は
      `build_fbx.py` の head 追従が **毎フレームの head→nose 方向を生で使っていた**こと（他ボーンは
      triangulate 側で平滑済みだが head 方向だけ素通し＝nose 検出のブレがそのまま頭の回転に乗っていた）。
      `_smoothed_head_dirs`（録画後オフラインなので前後対称窓 ±fps/6 ≒ 30fpsで±5frame のローパス。
      位相遅れを出さない）を追加し、head のみ平滑済み方向を使用。中立向き基準（`_median_head_dir`）は据置。
      検証: 合成データ（ノイズ付き首振り）でフレーム間ジッタ **0.259→0.040 rad（約85%減）**、
      真の動きとのズレも **0.210→0.065 rad** と改善（暴れ除去＝本来の向きに接近）。pytest 26本グリーン。
      **実機録画→Unity 取込で頭の落ち着きを最終確認したい。**
- 補足: 2眼の原理的限界（背面は三角測量の死角）は残るので、回転モーション自体の完全解消は不可。

→ 実機録画 → Unity 取込で確認するのが入口。

### アバタープレビュー（自分のモデルで動き確認）— Stage 1 完了（VRM・Mixamo FBX 実機確認済）
- ✅ **2026-06-01 実機確認: VRM・Mixamo FBX 両方で全身＋手足の追従を確認。**
  - Mixamo FBX のハマり所: three FBXLoader が各ボーンを**同名2重ノード(outer/inner)**で作る。
    名前キーで inner を掴むと前腕を回しても手が別枝で追従しない→`collectBones` を深さ優先で
    **最も浅い outer ノード採用**に修正して解消（skeleton.bones 先拾いはNG）。
  - 末端骨(手/足/頭)は駆動せず親追従（Pose は指/つま先検出が弱く、駆動すると world 固定で
    置いてけぼりになるため）。手首/足首の曲げは Pose 単体では出せない＝割り切り。
- ✅ **撮影前に自分の3Dモデル(.vrm/.glb/.fbx)を読み込み、棒人間の代わりにライブ駆動**して
      「録画前に変な動きにならないか」を予行確認できる（2026-06-01 実装）。本命は出力品質ではなく
      **撮影前の安心感**（最終FBXは従来のアニメ専用FBX＋各自リターゲットで品質出てる）。
  - 段階的フォールバック: VRM=規格の humanoid から**自動マップ**（ほぼ全自動）→ GLB/FBX=命名
    ヒューリスティック(Mixamo/Unity/Rigify/汎用) → 残りは**手動バインドUI** → コア骨が揃わなければ
    **棒人間に自動フォールバック**。アバター表示は**ON/OFFトグル**付き。
  - 実装: `frontend/src/avatar/{boneMap,loadAvatar,mapResolver,retarget,bindUI}.ts` ＋
    `preview3d.ts`/`main.ts`/`index.html`/`style.css`。依存 `@pixiv/three-vrm@3` 追加。
    数理は `build_fbx.py` のFK向き合わせ＋半球連続化を TS 移植（worldLandmarks→各骨swing回転）。
  - オフライン: vite が全依存をバンドル（CDN動的取得なし）。`npm run build` 成功・tsc クリーン。
  - VRM 注意: `vrm.humanoid.autoUpdateHumanBones=false` にして実ボーン直接駆動の上書きを防止済み。
  - **実機確認待ち**: 実際の VRM/GLB/FBX をブラウザで読み込んで駆動の見た目を確認（カメラ＋モデル必要）。
    既知の割り切り: アバターの前後向きがモデル次第で鏡像になる場合あり（オービットで回避可）／
    末端骨(手・足・頭)は回さない（rest維持）。

### キャラ焼き込み出力（Stage 2）— 実装完了・Blender E2E グリーン（実モデル実機確認待ち）
- ✅ **2026-06-01 実装**: 撮影モーションを読み込んだモデルに焼いて**キャラ入りFBX**を出力。
      編集画面に「自分のモデルに焼き込んで出力する（キャラ入りFBX）」ON/OFFを追加（撮影画面で
      アバター読込済み＝coreReady のときだけ表示）。出力ファイル名は `dualcam_character_...`。
  - 経路: 撮影画面で読んだ **File＋BoneMap** を編集画面へ持ち越し → `POST /export/retarget_fbx`
    （multipart: model + payload JSON{fps,frames,options,bone_map}）→ 動きは `/export/fbx` と
    **同じ `build_tpose_fbx_document` を再利用**（前傾レベリング・床接地・One Euro 共通化）→
    `scripts/build_retarget_fbx.py`（新規・**GPL隔離維持**, `import bpy` はこのサブプロセスだけ）が
    モデルを取込んで骨へ焼く。VRM は一時 `.glb` リネームで Blender 標準 glTF インポータに通す。
  - 数理は Stage1 のライブ転写（`frontend/src/avatar/retarget.ts`）を Blender に移植：
    駆動は「子骨もマップ済みの骨」14本前後、**末端骨(手/足/頭)は駆動せず親追従(FK)**、
    rest方向→撮影方向の最小回転(swing)＋半球連続化。v1 は **in-place（ルート移動なし）**で
    ライブプレビューの承認挙動と一致。
  - 骨名は **完全一致→正規化フォールバック**（mixamorig 接頭辞/記号差を吸収。`resolve_bone_bindings`）。
  - テスト: `tests/test_retarget_export.py`（純粋関数の単体＋**Blender 必須の自己完結E2E**
    ＝自前の `/export/fbx` 出力を「モデル」に identity マップで焼く）。実機で
    `driven_bones=14 frames=20 keyframes=280`・124KB の mesh+armature+anim FBX 生成を確認。pytest 32本緑。
  - **実機確認待ち**: 実際の VRM/GLB/Mixamo FBX を読み込み、焼き込みFBXを Unity/Blender で開いて
    キャラがモーションどおり動くか。既知の割り切り: 前後向きが鏡像になる場合あり／手首・足首の曲げ無し／
    在place（歩行の移動は乗らない）。
- ⬜ **Stage 2 拡張（TODO）**: ルートモーション（hips移動をモデル尺度にスケールして乗せる）・
      フットロック・他形式（VRM のスプリングボーン保持）など。
- ⬜ **フットロック / 足滑り補正**: 水平の相対ルートモーションは実装済。接地ロック(IK的)は未対応
- ⬜ **他DCCリターゲット対応**: Unity Humanoid は対応済。Blender系（Rokoko / Auto-Rig Pro 等）は
      上記アバタープレビューの BoneMap を流用すれば命名プロファイル出力も足しやすい
- ⬜ **Chest ボーンの Unity マッピング**: 出力に Chest はあるが Unity 自動マップは Spine 止まり（任意）

---

## 次セッションの入口

```bash
python run.py --setup   # 初回のみ
python run.py           # 起動 → http://localhost:8000
python run.py --rebuild # フロント編集後はこれ → ブラウザ Ctrl+Shift+R
.venv/Scripts/python -m pytest   # テスト（32本グリーン。焼き込みE2EはBlenderある時のみ実行）
```

- ログ: `server/data/logs/dualcam.log`（不具合調査）
- アーキテクチャ/データ形式: [CLAUDE.md](../CLAUDE.md)
- キャリブ手順: [docs/CALIBRATION.md](CALIBRATION.md) / カメラ設置: [docs/CAMERA_PLACEMENT.md](CAMERA_PLACEMENT.md)
- ライセンス制約: 本体MIT、`import bpy` は `scripts/build_fbx.py` のみ（サブプロセス／GPL隔離）
