# DualCam MoCap — プロジェクト状況・課題整理

最終更新: 2026-05-30

## サマリ（現状）

**エンドツーエンドで実機動作を確認済み。** 2台のWebカメラ → MediaPipe検出 → ブラウザ内
ステレオキャリブ → サーバー三角測量 → **Unity Humanoid 対応 FBX** 出力 → Unity の標準
Humanoid リターゲットで Mixamo X-bot に適用 → **録画どおり動くことをユーザーが確認**。

- 実機キャリブ達成: 再投影誤差 **RMS = 0.344px**（目安 <1.0）。
- 出力FBX: **T-poseバインド＋Humanoid骨名＋FK回転**（Unity Humanoid が自動マップ）。
- 自動テスト **17本グリーン**（三角測量・キャリブ数理・スケルトン・T-pose・HTTP E2E・FBX）。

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

### A. 出力精度
- [ ] **前傾姿勢で出力される**（ユーザー報告）。左カメラの2Dプレビューでは直立なのに、
      最終出力でわずかに前傾＆体が斜めになる。**要調査**:
  - キャリブ精度（奥行き方向の数度誤差の可能性）
  - 胴体合成方向（`skeleton.synthesize_joints` の hips/spine/chest/neck 合成）
  - 座標変換（`skeleton.camera_to_blender_world`）やカメラのトーイン角の扱い
  - 関連: `server/app/core/skeleton.py`, `humanoid.py`, `calibration.py`
- [ ] **ゆっくり1回転（360°ヨー回転）のモーションが破綻する**（ユーザー報告）。直立など正面系は
      Unity取り込みまでOK確認済みだが、被写体が背を向ける局面で出力が崩れる。**要調査**:
  - 2台とも正面寄り配置だと**背面が三角測量の死角**になり、奥行きが不定になる。
  - 背面時に MediaPipe の左右ランドマークが入れ替わる/visibility低下 → 関節が飛ぶ。
  - 回転で関節方向ベクトルが反転し、`humanoid.py` のFK回転がジンバル的に破綻する可能性。
  - 関連: `skeleton.synthesize_joints` / `humanoid.py`（FK回転）/ `triangulate.py`（visibility補間）。
- [ ] ジッタ除去を One Euro Filter 化（現状は移動平均のみ）。`triangulate.py` / `humanoid.py`
- [ ] 床推定・接地・ルートモーション安定化。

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
1. **A（前傾の調査）**: B・C・D 完了済み。残る品質課題の本命。原因切り分け（キャリブ精度／胴体合成／座標変換）から。
2. **A（ジッタ除去 One Euro Filter）**: 移動平均からの置換で見栄え向上。
3. **E（head ボーン追従）/ F（オフライン配信）**: 後フェーズ。

> B・C・D は 2026-05-30 に実装。tsc/viteビルドで検証済み。**キャリブのソロ撮影体験だけ実機UI確認待ち**。
