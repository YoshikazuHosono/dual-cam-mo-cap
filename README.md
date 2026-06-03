# DualCam MoCap

**2台のWebカメラ映像から全身モーションキャプチャを行い、FBX を書き出すセルフホスト型OSS。**
出力FBXは **Unity / Blender 両対応**。ゲーム・3D制作向け。

```
Browser (2 cams, MediaPipe)  →  Server (OpenCV triangulation)  →  Blender (bpy, FBX export)
```

- ブラウザで2台のカメラ映像を取得し、MediaPipe Pose Landmarker で各視点の関節（2D + 信頼度）を検出
- サーバーで2視点をステレオ三角測量し、3D関節座標を毎フレーム復元
- 復元した3D座標をボーンアニメーションに変換し、Blender をサブプロセスで叩いて FBX 出力

### この OSS の立ち位置（差別化）

先行OSS（[FreeMoCap](https://github.com/freemocap/freemocap) / [Pyxy3D](https://pypi.org/project/pyxy3d/)）は
キャリブレ・三角測量・FBX出力のコアを持ちますが、本プロジェクトは
**「ブラウザUI + リアルタイム3Dプレビュー + トリミングだけのシンプル編集 + ワンクリックFBX」**
という滑らかなUXで差別化します。バックエンドのコアは先人に学び、UXで勝負する方針です。

---

## 必要なもの

| 種類 | バージョン | 備考 |
|------|-----------|------|
| Python | 3.10+ | サーバー（FastAPI / OpenCV / NumPy） |
| Node.js | 18+ | フロントのビルド（Vite + TypeScript） |
| Blender | 4.0+（5.1 で動作確認） | **FBX出力に必須**。`bpy` は外部プロセスとして呼ぶ |
| Webカメラ | 2台推奨 | 1台でもプレビューは動くが3D復元には2台必要 |

> Blender は自動検出します（`BLENDER_PATH` 環境変数 > `PATH` 上の `blender` > OS別の標準インストール先）。
> 見つからない場合は `server/.env`（`.env.example` 参照）に `BLENDER_PATH` を設定してください。

---

## クイックスタート（コマンド一発）

```bash
git clone <this-repo> dualcam-mocap
cd dualcam-mocap

# 初回セットアップ（.venv 作成・Python依存導入・フロントのビルドまで自動）
python run.py --setup

# 起動 → ブラウザで http://localhost:8000 を開く
python run.py
```

ブラウザでアクセスすると、カメラ許可を求められます。許可するとプレビューが始まります。

> **オフライン運用について**: MediaPipe の WASM とポーズ推定モデルはビルド時に
> `frontend/public/mediapipe/` へ自動同梱されます（CDN 直読みはしない＝**起動後はネット不要**）。
> WASM は `node_modules` からコピー、**モデル(lite .task ≈5.6MB)は初回ビルド時に1度だけダウンロード**するため、
> 初回 `--setup` のときだけネット接続が必要です。失敗してもビルドは止まりません
> （後から `cd frontend && npm run vendor:mediapipe` で取得し直せます）。

### 開発モード（ホットリロード）

フロントを編集しながら開発する場合は、2プロセスで動かします。

```bash
# ターミナル1: サーバー（自動リロード）
python run.py --dev

# ターミナル2: フロント（Vite dev server。:5173 で開く。/reconstruct 等は :8000 へプロキシ）
cd frontend && npm run dev
```

---

## 使い方（ユーザー体験フロー）

1. **起動** … `python run.py`
2. **カメラ接続** … 画面のプルダウンで左右2台のカメラを選ぶ（1台でも可だが精度低下の案内が出ます）
3. **アクセス** … `http://localhost:8000`
4. **リアルタイム3Dプレビュー** … 検出したスケルトンが3D表示される（ドラッグで回転 / ホイールでズーム）
5. **録画開始** … 「● 録画」を押すと **3秒カウントダウン後に録画開始**
6. **録画終了 → 編集画面へ** … 「■ 停止」で編集画面に遷移
7. **トリミング** … 開始フレーム・終了フレームをスライダーで選ぶ（中央プレビューで位置確認）
8. **FBX出力** … スケール・上方向(Y/Z)を選んで「FBX を書き出す」→ ダウンロード

> リアルタイムプレビューは MediaPipe の各視点3D推定ベースの簡易表示です。
> 厳密な三角測量は録画後にサーバーが行います。

> **カメラの置き方で精度が大きく変わります。** アプリの「📐 カメラ設置ガイド」ボタン、または
> [docs/CAMERA_PLACEMENT.md](docs/CAMERA_PLACEMENT.md) を参照（水平に・胸〜腰の高さ・約2.5〜3m・左右に開いて）。
> とくにカメラを**下向き（俯角）**にすると直立が前傾して出力されます（出力オプションの自動補正は既定ON）。

---

## 実機が無くても試す（ダミーデータ経路）

カメラやキャリブレーションが無くても、合成した2視点ランドマークで全経路を検証できます。

```bash
# コア＋E2Eのテスト（Blender があれば FBX 出力まで検証）
.venv/Scripts/python -m pytest          # Windows
.venv/bin/python -m pytest              # macOS / Linux

# 合成モーション → 三角測量 → FBX を1コマンドで（FBXが out/ に出る）
.venv/Scripts/python server/scripts/demo_dummy_export.py --out out/dummy_mocap.fbx
```

サーバー起動中なら、ブラウザ無しでもAPIだけで試せます:

```bash
curl "http://localhost:8000/api/dummy-request?num_frames=60" > req.json
curl -X POST http://localhost:8000/reconstruct -H "Content-Type: application/json" -d @req.json
```

---

## キャリブレーション

正確な3D復元にはステレオキャリブレーションが必要です（未設定だと合成リグでフォールバックし、
動きはするが**奥行きが不正確**）。**ブラウザの「キャリブレーション」ボタンから実施できます。**

1. 印刷用チェッカーボードを用意 — `docs/checkerboard_9x6_25mm.svg` を
   **100%（フィット無効）で印刷**し、平らな板に貼る（スケールバー「50mm」を定規で確認）。
   別仕様は `python server/scripts/make_checkerboard.py --inner-cols 9 --inner-rows 6 --square-mm 25`。
2. カメラ2台を**固定**（配置は[カメラ設置ガイド](docs/CAMERA_PLACEMENT.md)参照）。アプリで「キャリブレーション」→ ボードを両カメラに同時に映しながら、
   角度・距離・位置を変えて「ペアを撮影」を15回ほど。両方で検出（緑点）されたペアだけ採用。
3. 「キャリブ実行」→ 再投影誤差(RMS)が表示され `server/data/calibration.json` に保存。
   **以降の録画から正しい奥行きで復元**されます（RMS<1.0px が目安）。

詳しいコツは **[docs/CALIBRATION.md](docs/CALIBRATION.md)**。API は `POST /calibrate`（一括）と
`POST /calibrate/detect`（撮影中の検出フィードバック）。

---

## API エンドポイント

| メソッド | パス | 役割 |
|---------|------|------|
| GET  | `/health` | 動作確認（Blender検出・キャリブ有無） |
| POST | `/calibrate` | チェッカーボード画像 → ステレオキャリブレーション |
| POST | `/reconstruct` | 2視点ランドマーク列 → 3D関節列 |
| POST | `/export/fbx` | 3D関節列 → Blenderで FBX 生成しダウンロード |
| GET  | `/api/dummy-request` | 実機なしで試す合成リクエスト |

データ形式（モジュール間の契約）は [CLAUDE.md](CLAUDE.md) を参照。

---

## ログ / トラブルシュート

サーバーとフロントエンドのログは **1つのファイルに集約**されます:

```
server/data/logs/dualcam.log
```

- サーバー側（`reconstruct` / FBX生成 / Blender失敗 など）と、ブラウザ側のエラー・イベントが
  時刻付きで記録されます（ブラウザのエラーは `POST /log` 経由で同じファイルへ）。
- 起動したターミナルにも同じ内容が出ます。
- 不具合が出たら、このファイル（特に `ERROR` 行）を見れば原因を追えます。**そのまま貼って共有すればOK**。
- ブラウザの DevTools コンソール（F12）にも `[dualcam]` 付きで同じログが出ます。
- 重大なエラー（MediaPipe初期化失敗・未捕捉例外）は画面上部のステータスにも表示され、無言で固まりません。

---

## ディレクトリ構成

```
dualcam-mocap/
├── run.py                       # ワンコマンド起動（venv/依存/ビルド/uvicorn）
├── frontend/                    # TypeScript + Vite + MediaPipe + Three.js
│   └── src/
│       ├── main.ts              # UI配線・画面遷移（撮影↔編集）
│       ├── camera.ts            # 2台カメラの列挙・バインド
│       ├── pose.ts              # MediaPipe Pose ラッパ
│       ├── preview3d.ts         # Three.js リアルタイム3Dスケルトン
│       ├── recorder.ts          # 3秒カウントダウン・2視点バッファ
│       ├── editor.ts            # トリミング編集 + FBX出力
│       ├── api.ts / types.ts    # サーバー通信・共有型
│       └── style.css
├── server/                      # Python 3.10+ / FastAPI
│   ├── app/
│   │   ├── main.py              # FastAPI ルーティング
│   │   ├── models.py            # Pydantic スキーマ
│   │   ├── blender.py           # Blender をサブプロセス起動（bpy は import しない）
│   │   ├── config.py            # パス・設定
│   │   └── core/
│   │       ├── triangulate.py   # cv2.triangulatePoints + スムージング
│   │       ├── calibration.py   # stereoCalibrate + 保存/読込 + 合成リグ
│   │       ├── skeleton.py      # 33点 → ボーン階層・FBX中間JSON
│   │       └── synthetic.py     # 合成モーション（ダミー経路）
│   └── scripts/
│       ├── build_fbx.py         # ★Blender内で実行される独立スクリプト（唯一 import bpy する）
│       └── demo_dummy_export.py # ダミーE2Eデモ
├── tests/                       # pytest（三角測量・スケルトン・E2E）
└── docs/CALIBRATION.md
```

---

## ライセンス

本体は **MIT License**（[LICENSE](LICENSE)）。

### Blender（bpy / GPL）の扱い ― 重要

FBX 出力は Blender の `bpy`（**GPL**）を使いますが、GPL の伝染を避けるため
**Blender は必ず外部サブプロセスとして呼び出します**:

```bash
blender --background --python server/scripts/build_fbx.py -- --input <json> --output <fbx>
```

- サーバー本体（MIT側）のコードには **`import bpy` を一切書きません**。
- `server/scripts/build_fbx.py` だけが Blender 内で実行される独立スクリプトで、
  本体とは **ファイル（JSON/FBX）と標準入出力・終了コードのみ**で疎結合に連携します。

### 依存ライブラリのライセンス

| ライブラリ | ライセンス |
|-----------|-----------|
| MediaPipe (`@mediapipe/tasks-vision`) | Apache-2.0 |
| OpenCV (`opencv-python`) | Apache-2.0 |
| FastAPI / pydantic | MIT |
| uvicorn | BSD-3-Clause |
| NumPy / SciPy | BSD-3-Clause |
| Three.js | MIT |
| Vite / TypeScript | MIT / Apache-2.0 |
| Blender (`bpy`) | GPL（外部プロセスとして利用、本体に非リンク） |

### クレジット

ステレオキャリブレーション・三角測量・Blender経由のFBX出力の手法は、先行OSSの
**[FreeMoCap](https://github.com/freemocap/freemocap)**（AGPL/関連ライセンス）および
**[Pyxy3D](https://pypi.org/project/pyxy3d/)**（BSD）を参考にしています。
コードの直接流用はしていませんが、設計の学びに感謝します。

---

## 既知の制約 / TODO（このフェーズは「動く土台」が目標）

- ボーン回転は **位置ベースの素朴実装**（Blender側で関節追従→ベイク）。Stretch To による
  伸縮が乗るため、回転のみの厳密リターゲットは今後対応。
- ジッタ除去は簡易移動平均のみ（One Euro Filter は TODO）。
- visibility が低い点の扱いは時間補間のみ（信頼度重み付けは TODO）。
- 床の推定・ルートモーションの安定化は未実装。
- 左右カメラは同解像度前提（異解像度対応は TODO）。
- 複数人・手指の細かいトラッキングはスコープ外。
- MediaPipe の wasm/モデルはビルド時に `frontend/public/mediapipe/` へ同梱され、
  起動後はネット不要で動作（CDN 直読みはしない）。同梱物の取得は初回 `--setup` のときだけ。
