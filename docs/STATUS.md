# DualCam MoCap — プロジェクト状況・課題整理

最終更新: 2026-05-30

## サマリ（現状）

**エンドツーエンドで実機動作を確認済み。** 2台のWebカメラ → MediaPipe検出 → ブラウザ内
ステレオキャリブ → サーバー三角測量 → **Unity Humanoid 対応 FBX** 出力 → Unity の標準
Humanoid リターゲットで Mixamo X-bot に適用 → **録画どおり動くことをユーザーが確認**。

- 実機キャリブ達成: 再投影誤差 **RMS = 0.344px**（目安 <1.0）。
- 出力FBX: **T-poseバインド＋Humanoid骨名＋FK回転**（Unity Humanoid が自動マップ）。
- 自動テスト **23本グリーン**（三角測量・One Euro・スパイク除去・キャリブ数理・スケルトン・前傾レベリング・T-pose・HTTP E2E・FBX）。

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
- [ ] 床推定・接地・ルートモーション安定化（leveling は**向きのみ**。接地 z=0 合わせは別途）。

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
- [ ] **head ボーン追従**（現状 rest固定で中立化＝うなずき等が乗らない）。
      耳・鼻ランドマークから頭の向きベクトルを作って追従させる。`humanoid.py`/`build_fbx.py`。

### F. その他
- [x] **カメラ設置ガイド（図）追加**（2026-05-30）。`server/scripts/make_camera_layout.py` が
      上面図＋側面図のSVGを `docs/camera_layout.svg` と `frontend/public/camera_layout.svg` に生成。
      アプリに `📐 カメラ設置ガイド` ボタン＋パネル（`frontend/src/cameraGuide.ts`）。`docs/CAMERA_PLACEMENT.md` 新規、
      README/CALIBRATION から相互リンク。要点: 距離2.5〜3m・間隔1m・視差50〜60°・胸〜腰の高さ・**水平**（下向き厳禁）・背面は不得手。
- [x] **`demo_dummy_export.py` の修正**（既存バグ）。Humanoid移行(f5bb4dc)後も旧 `skeleton.build_fbx_document` を
      使っていて `rest_head` KeyError で落ちていた。本番と同じ `humanoid.build_tpose_fbx_document` に修正し E2E復旧。
- [ ] MediaPipe モデル/wasm の**ローカル配信**（完全オフライン運用）。`frontend/src/pose.ts` のCDN URL差替。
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
2. **A（床接地・ルートモーション）**: leveling は向きのみ。足を z=0 に接地させる処理は別途。
3. **E（head ボーン追従）/ F（オフライン配信）/ E（他DCCリターゲット）**: 後フェーズ。

> A の一次対応（前傾レベリング＋One Euro＋360°緩和）と F（カメラ設置ガイド）は 2026-05-30 に実装。
> 検証: pytest **23本グリーン**（新規6本）／`npm run build`(tsc+vite) 通過／Blender E2E（`demo_dummy_export`）でFBX生成成功／
> 設置図SVGをブラウザプレビューで目視。**A の精度改善の体感とキャリブのソロ撮影体験は実機UI確認待ち**。
