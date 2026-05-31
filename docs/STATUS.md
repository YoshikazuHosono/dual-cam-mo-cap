# DualCam MoCap — プロジェクト状況・課題整理

最終更新: 2026-05-30

## サマリ（現状）

**エンドツーエンドで実機動作を確認済み。** 2台のWebカメラ → MediaPipe検出 → ブラウザ内
ステレオキャリブ → サーバー三角測量 → **Unity Humanoid 対応 FBX** 出力 → Unity の標準
Humanoid リターゲットで Mixamo X-bot に適用 → **録画どおり動くことをユーザーが確認**。

- 実機キャリブ達成: 再投影誤差 **RMS = 0.344px**（目安 <1.0）。
- 出力FBX: **T-poseバインド＋Humanoid骨名＋FK回転**（Unity Humanoid が自動マップ）。
- 自動テスト **26本グリーン**（三角測量・One Euro・スパイク除去・キャリブ数理・スケルトン・前傾レベリング・床接地・T-pose・HTTP E2E・FBX）。

---

## ✅ 完了・検証済み

| 領域 | 内容 | 検証 |
|------|------|------|
| 三角測量 | `triangulate.py` cv2ラッパ＋欠損補間＋移動平均 | 合成データで往復誤差<1e-6 |
| キャリブ | `calibration.py` stereoCalibrate＋保存/読込＋合成リグ。`/calibrate` `/calibrate/detect`（SB検出） | 合成投影で復元誤差<5mm、実機RMS0.344 |
| ブラウザ内キャリブ | `frontend/src/calibration.ts` ペア撮影→検出FB→実行→保存 | 実機でRMS表示・保存OK |
| スケルトン | `skeleton.py` 33点→合成関節→骨階層、座標変換(Z-up) | テスト済み |
| **FBX出力** | `humanoid.py`（T-poseバインド構築）＋`scripts/build_fbx.py`（FK回転・GPL隔離サブプロセス） | 実Blenderでバインド=T-pose・アニメ確認 |
| フロント撮影 | 2カメラ・MediaPipe・Three.js 3Dプレビュー・3秒カウントダウン録画・トリミング編集 | 実機UI動作 |
| ロギング | server＋frontend を `server/data/logs/dualcam.log` に集約、`/log` 経由 | 動作確認 |
| 起動/配布 | `run.py` 一発起動、README、印刷用チェッカーボードSVG生成 | 動作確認 |
| リターゲット | **Unity Humanoid** で X-bot に適用→録画どおり再生 | ユーザー確認済み |

---

## 🔧 課題・バックログ

### A. 出力精度 — 一次対応実施（2026-05-30）。**実機での最終確認待ち**
- [x] **前傾姿勢で出力される** → **対応**。原因は座標変換 `skeleton.camera_to_blender_world` が
      「カメラY軸＝真下」を決め打ちしていたこと（机/モニタ上のカメラの俯角・ロールがそのまま前傾・斜めに化けていた）。
      `skeleton.estimate_up_vector`（体軸=neck-hips＋hips-ankleの時間中央値で鉛直を推定）＋
      `skeleton.level_to_upright`（推定upを+Zへ最小回転で立て直す剛体回転）を追加し、`humanoid.build_tpose_fbx_document`
      に `level_ground=True`（既定ON）で適用。編集画面の出力オプションに**「床の傾きを自動補正」トグル**（既定ON／
      意図的に傾く演技ではOFF）。テスト: `test_skeleton`（推定・leveling）/ `test_humanoid`（18°前傾→鉛直復元）。
      物理的にカメラを水平に置くのが一番なので**カメラ設置ガイド**（下記F）も追加。**実機で直立が直立に出るか要確認**。
- [~] **360°ヨー回転で破綻** → **部分緩和（原理的限界は残る）**。
  - 関節の飛び: `triangulate.reject_velocity_spikes`（変位の頑健閾値=中央値+k·MADで外れ値除去→時間補間）を追加。
  - FKのジンバル的ポップ: `build_fbx.py` のFKで**クォータニオン符号を前フレームと同半球に連続化**（dot<0で反転）。
  - 幾何的限界: 2台正面配置だと**背面は三角測量の死角**。完全な解消は2眼では不可。設置ガイドで「広め配置で緩和・
    背面は不得手」と期待値を明示。**実機で回転モーションの破綻が減るか要確認**。
- [x] ジッタ除去を **One Euro Filter 化** → `triangulate.one_euro_filter` を追加し `reconstruct_sequence` の平滑を置換
      （`fps` 引数追加）。`humanoid` 側の平滑も One Euro（二重平滑を避け軽め）。`_moving_average` は後方互換で残置。
      テスト: `test_triangulate`（ジッタ減＋ランプ追従／スパイク除去）。
- [x] **床接地（足を z=0 に合わせる）** → **対応**。`skeleton.ground_to_floor`（各フレームの最も低い
      足の点＝つま先/かかと/くるぶしの z の低パーセンタイルを床とみなし、全点を鉛直方向へ平行移動）を追加し、
      `humanoid.build_tpose_fbx_document` で leveling 後に適用（`level_ground=True` と連動）。低パーセンタイルなので
      検出の下振れスパイクを拾わず、片足を上げる歩行でも接地足を基準に床を取る。その場始点offsetは z を触らない
      よう修正し接地基準を保存。bind T-pose も床に立つ（hips高=接地からの実測高）。テスト: `test_skeleton`
      （接地・片足上げ無視）/ `test_humanoid`（直立で最低足が z≈0）。
- ルートモーション: 水平(x,y)は **hips始点を原点へ寄せる相対ルートモーション**（その場始点）で実装済み。
  足滑り補正・接地ロック（IK的なフットロック）は未対応 → 必要なら後フェーズ。

### B. キャリブレーションUX（ソロ実施を可能に）※ユーザー要望 — ✅ 実装済（2026-05-30）
- [x] **リアルタイム検出表示**: キャリブ画面に入ると ~2.5fps（400ms throttle）で
      `/calibrate/detect` を叩き続け、**緑/赤の点をライブ表示**。`calibration.ts` の `tick`/`runDetect`。
- [x] **自動撮影フロー**: 「自動撮影」トグルON中は **両カメラ緑→3秒カウントダウン→自動撮影→5秒クールタイム**
      を繰り返す。`calibration.ts` の `driveAuto`（search/countdown/cooldown ステートマシン）。
      **目標 `TARGET_PAIRS=20` で自動停止**し「✅ 集まった→実行して」を表示（上限ではなく止め時の合図）。
      デカ文字に進捗 `N/20枚` を常時表示。`MIN_PAIRS=8` で実行可、サーバー側の絶対最低は3組。
- [x] **カメラ前のユーザー向け大きな文字案内**: 録画と同じ `#countdown` オーバーレイを流用し、
      「映してね」「3,2,1」「📸 N枚目OK」を**画面いっぱいの大きな文字**で表示。`#countdown.guide`（style.css）。
      - 補足: 動作は `npx tsc` / `npx vite build` で検証。**実機UIでのソロ撮影体験はユーザー確認待ち**。

### C. プレビューUX ※ユーザー要望 — ✅ 実装済（2026-05-30）
- [x] **再生ボタン**: ユーザー判断で**編集画面**に配置。トリミング選択範囲を fps に沿って
      ▶/⏸ で自動スクラブ再生。`editor.ts` の `startPlay`/`stopPlay`、`.btn-play`（style.css）。
- [x] **プレビューウィンドウを大きく**: `#preview3d` を `height: clamp(420px,60vh,720px)` に拡大（style.css）。

### D. 出力ファイルUX ※ユーザー要望 — ✅ 実装済（2026-05-30）
- [x] DLファイル名に **バージョン＋タイムスタンプ**: 既定 `dualcam_mocap_v<ver>_YYYYMMDD-HHMM.fbx`。
      バージョンは **package.json を単一ソース**に `vite.config.ts` が `__APP_VERSION__` を注入→`src/version.ts`。
- [x] ファイル名は**デフォルトのまま**＋**テキスト入力欄**で上書き可（`.fbx`補完・不正文字除去）。`editor.ts`。

### E. リターゲット対応の拡大
- [ ] Unity Humanoid: **済**。
- [ ] 他DCC個別対応（Blenderリターゲットアドオン Rokoko/Auto-Rig Pro 等）。後フェーズ。
- [x] **head ボーン追従** → **対応**（2026-05-31）。`build_fbx.py` で頭ボーンを rest方向(+Z)基準でなく
      **「中立向き＝撮影中の head→nose 方向の中央値」基準**にし、各フレームのそこからのズレ(うなずき/首振り)
      だけを回転として乗せる（`_median_head_dir` 追加）。中立では無回転＝お辞儀しない。rest幾何は不変なので
      Unity 自動マップに影響なし。検証: 頭を振る合成データで Blender 上の Head 回転がフレームで変化
      （Blender で FBX 再生成OK／25°ピッチのうなずき合成データで Head 回転が spread≈23° と追従するのを確認）。
      **roll(左右の頭傾け)は未対応**（鼻方向のみのため／他ボーンと同じ swing 方式）。

### F. その他
- [x] **カメラ設置ガイド（図）追加**（2026-05-30）。`server/scripts/make_camera_layout.py` が
      上面図＋側面図のSVGを `docs/camera_layout.svg` と `frontend/public/camera_layout.svg` に生成。
      アプリに `📐 カメラ設置ガイド` ボタン＋パネル（`frontend/src/cameraGuide.ts`）。`docs/CAMERA_PLACEMENT.md` 新規、
      README/CALIBRATION から相互リンク。要点: 距離2.5〜3m・間隔1m・視差50〜60°・胸〜腰の高さ・**水平**（下向き厳禁）・背面は不得手。
- [x] **`demo_dummy_export.py` の修正**（既存バグ）。Humanoid移行(f5bb4dc)後も旧 `skeleton.build_fbx_document` を
      使っていて `rest_head` KeyError で落ちていた。本番と同じ `humanoid.build_tpose_fbx_document` に修正し E2E復旧。
- [x] **MediaPipe モデル/wasm のローカル配信（完全オフライン運用）** → **対応**（2026-05-31）。
      `frontend/scripts/vendor-mediapipe.mjs` が WASM 一式を `node_modules` から、モデル(lite .task≈5.6MB)を
      初回のみ公式からDLして `frontend/public/mediapipe/` へ同梱。`package.json` の `prebuild`/`predev` で
      `npm run build`/`dev` 時に自動実行。`pose.ts` は CDN/GCS 直読みをやめ `/mediapipe/wasm`・
      `/mediapipe/models/pose_landmarker_lite.task` のローカル絶対パスに変更（FastAPI/Vite とも root 配信）。
      同梱物は gitignore（`frontend/public/mediapipe/`）。検証: `npm run build` 成功で `dist/mediapipe/`
      に wasm13＋モデル(lite 5.6MB)出力を確認。**起動後はネット不要**、初回ビルドのみモデルDLにネット要。
- [x] **オーバーレイ点の画面端ズレを修正**（2026-05-31）。キャリブの緑点（と撮影プレビューの骨）が
      画面端ほどズレて表示されていた。原因は **オーバーレイ canvas の内部解像度が 320×240(4:3) 固定**で、
      カメラ実映像(16:9想定)と縦横比が食い違い、`object-fit: cover` のトリミング量が video と canvas で
      ズレていたこと（中央一致・端へ向かうほど発散）。`frontend/src/overlay.ts` の `syncOverlaySize` を新設し、
      描画毎に canvas を `video.videoWidth/Height` に同期（比率が揃えば cover が両者に同一変換→端まで一致）。
      `calibration.ts`(`drawCorners`)・`main.ts`(`drawOverlay`) 両方に適用。低解像度由来の点のガビつきも解消。
      緑点の半径は解像度比例（`max(3, w*0.01)`）に。検証: `npx tsc --noEmit` 通過／`vite build` 成功。
      **実機で精度向上をユーザー確認済み（端の緑点が角に乗る）**。
- [x] **`run.py` の dist 再ビルド地雷を解消**（2026-05-31）。`ensure_frontend_built` が
      **「dist があればビルドしない」**仕様で、フロントを編集しても `python run.py` が古い dist を配信し続け
      「変えたのに反映されない」が起きていた（緑点サイズ調整時に発覚）。`--rebuild` フラグを追加し
      `ensure_frontend_built(force=...)` で既存distでも明示的に作り直せるように。**今後フロント編集後は
      `python run.py --rebuild` → ブラウザ Ctrl+Shift+R**（dist はディスク配信なのでサーバー再起動は不要）。
- [ ] Chest ボーンの Unity マッピング（任意）。出力には Chest があるが Unity 自動マップは Spine 止まり。

---

## 次セッションの入口

```bash
python run.py --setup   # 初回のみ
python run.py           # 起動 → http://localhost:8000
.venv/Scripts/python -m pytest   # テスト
```

- ログ: `server/data/logs/dualcam.log`（不具合調査）
- アーキテクチャ/データ形式: [CLAUDE.md](../CLAUDE.md)
- キャリブ手順: [docs/CALIBRATION.md](CALIBRATION.md)
- ライセンス制約: 本体MIT、`import bpy` は `scripts/build_fbx.py` のみ（サブプロセス／GPL隔離）

### 優先度の目安（次にやるなら）
1. **A の実機確認**: 前傾レベリングで直立が直立に出るか／回転モーションの破綻が減ったかを実機録画→Unity取込で確認。
   過補正（意図的な傾き演技が立ってしまう）があればトグルOFFで運用、必要なら up 推定の重みを調整。
2. **F（Chest マッピング）/ E（他DCCリターゲット）**: 後フェーズ（Chest は任意・Unity側で要確認）。
3. **A（フットロック）**: 床接地は対応済。足滑りを消す接地ロックは必要になれば別途。

> A の一次対応（前傾レベリング＋One Euro＋360°緩和）と F（カメラ設置ガイド）は 2026-05-30 に実装。
> **2026-05-31: A の床接地（`ground_to_floor`）を実装**（足を z=0 に接地）。pytest **26本グリーン**（新規2本）／
> Blender E2E（`demo_dummy_export`）でFBX生成成功（21ボーン＋ベイクアニメ・再読込検証）。
> 検証(過去分): `npm run build`(tsc+vite) 通過／設置図SVGをブラウザプレビューで目視。
> **A の精度改善の体感（前傾・床接地）とキャリブのソロ撮影体験は実機UI確認待ち**。
