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
- [ ] ジッタ除去を One Euro Filter 化（現状は移動平均のみ）。`triangulate.py` / `humanoid.py`
- [ ] 床推定・接地・ルートモーション安定化。

### B. キャリブレーションUX（ソロ実施を可能に）※ユーザー要望
- [ ] **リアルタイム検出表示**: 撮影ボタン待ちでなく、毎フレーム（throttle ~2-3fps）で
      `/calibrate/detect` を叩き、**緑の点をライブ表示**。両カメラで検出が揃ったら自動進行。
      - 実装: `frontend/src/calibration.ts` に検出ループ追加（`/calibrate/detect` 既存）。
- [ ] **自動撮影フロー**: 両カメラ緑が揃ったら **3秒カウントダウン→自動撮影→5秒クールタイム**。
- [ ] **カメラ前のユーザー向け大きな文字案内**: 実施者はカメラ前でPC画面が見えない。
      録画カウントダウンのように、**画面いっぱいの大きな文字**で「構えて」「3,2,1」「撮影」等を出す。
      - 実装: `main.ts` の `#countdown` オーバーレイ流用、`calibration.ts` から駆動、`style.css`。

### C. プレビューUX ※ユーザー要望
- [ ] **再生ボタン**: プレビュー画面に録画/プレビューの再生ボタンを追加。
- [ ] **プレビューウィンドウを大きく**（現状小さい）。`#preview3d` の高さ拡大・レイアウト調整。
      - 実装: `frontend/index.html`, `style.css`, `preview3d.ts`, `main.ts`。

### D. 出力ファイルUX ※ユーザー要望
- [ ] DLファイル名に **DualCamMoCapのバージョン＋タイムスタンプ** を含める
      （例: `dualcam_mocap_v0.1.0_20260530-2230.fbx`）。
- [ ] ファイル名は**デフォルトはこのまま**＋**テキスト入力欄**で指定可能に。
      - 実装: `frontend/src/editor.ts`（`downloadBlob` のファイル名生成）、バージョン定数の参照元を用意。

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
1. **B（キャリブUX）**: ソロ実施が困難だと使ってもらえない。体験の要。
2. **C・D（プレビュー/出力UX）**: 小改修で効果大。
3. **A（前傾の調査）**: 品質。原因切り分けから。
