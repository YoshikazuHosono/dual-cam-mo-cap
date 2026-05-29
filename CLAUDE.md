# CLAUDE.md — DualCam MoCap

このファイルは Claude Code が常に参照するプロジェクト仕様書です。
実装方針・技術選定・制約・ライセンスルールが全部ここにあります。

---

## プロジェクト概要

**2台のカメラ映像から全身モーションキャプチャを行い、FBX を書き出すセルフホスト型OSS。**

- ブラウザで2台のカメラ映像を取得し、MediaPipe Pose Landmarker で各視点の関節（2D + 信頼度）を検出
- サーバーで2視点をステレオ三角測量し、3D関節座標を毎フレーム復元
- 復元した3D座標をボーンアニメーションに変換し、Blender を介して FBX 出力
- 出力FBXは **Unity / Blender 両対応**

```
Browser (2 cams, MediaPipe)  →  Server (OpenCV triangulation)  →  Blender (bpy, FBX export)
```

## 用途・前提（変更しないこと）

- 用途: **ゲーム / 3D制作**
- 運用: **セルフホスト**（各自が自分のPCで起動。公開サーバーは作らない）
- 対象: **単一人物**トラッキング
- カメラ: Webカメラ2台
- キャリブレーション: **あり**（チェッカーボードでステレオキャリブレーション）
- 精度方式: MediaPipe ベース（マーカーレス）+ 2眼ステレオ
- UI: **ブラウザUI**（localhost にアクセスして使う）。ネイティブGUIは採用しない。
  理由 → ブラウザならUI/カメラAPI/配布がOS非依存で、Win/Mac/Linuxのクロスプラットフォーム
  対応コストが実質ゼロになる。重い計算はローカルのPythonサーバーが担う構成のため、
  「コマンド一発で起動 → ブラウザで操作」で完結できる。

## ユーザー体験フロー（確定仕様・これに沿って作ること）

このアプリが満たすべきユーザー体験は以下の通り。**この一連の流れがスムーズに通ることが最優先**。
機能の有無より、この体験の自然さを重視する。

1. **起動** … OSSをDL後、コマンド一発でサーバー起動（例: `dualcam` や起動スクリプト）
2. **カメラ接続** … カメラ2台を起動（1台でも動くが精度が落ちる、という案内を出す）
3. **アクセス** … ブラウザで `http://localhost:XXXX` にアクセス（ポート番号は固定 or 起動時に表示）
4. **リアルタイム表示** … キャプチャされたモーション（3Dスケルトン）がリアルタイムにプレビュー表示される
5. **録画開始** … 録画ボタンを押すと **3秒のカウントダウン後に録画開始**（構えるための猶予）
6. **録画終了 → 編集画面へ** … 録画終了ボタンで編集画面に遷移する
7. **編集（トリミングのみ）** … 編集画面では **先頭と終端のトリミングのみ** 可能（凝った編集機能は入れない）
8. **FBX出力** … 完了ボタンで FBX を書き出す。出力オプション（軸の向き・スケール・fps等）が
   必要ならこの画面で選択させる

### UX上の注意
- リアルタイムプレビュー（手順4）は MediaPipe の2D検出をベースに、簡易的な3D表示でよい。
  厳密な三角測量はサーバー側で録画後に行ってよいが、**プレビューで「ちゃんと動いてる感」は必須**。
- 手順7のトリミングは「開始フレーム」「終了フレーム」を選ぶだけのシンプルUIにする。
  タイムライン上で2点指定する程度でよい。スコープを広げないこと。
- カウントダウン（手順5の3秒）は画面に大きく数字を出す。

## 先行OSSの参考方針

同種の先行OSSが既に存在する。**ゼロから悩まず、これらの実装を参考にしてよい**
（ライセンスを尊重し、流用する場合は適切にクレジット・ライセンス表記すること）。

- **FreeMoCap** (https://github.com/freemocap/freemocap)
  … 複数Webカメラ + ChArUcoボードでキャリブレ → 三角測量 → Blender経由でFBX/blend/gltf出力。
  キャリブレーションと三角測量、Blenderを別プロセスで叩くFBX出力の手法が大いに参考になる。
  ただし**デスクトップGUIアプリでリアルタイムプレビューやトリミングUIは弱い**ため、
  そこが本プロジェクトの差別化ポイント。
- **Pyxy3D** (https://pypi.org/project/pyxy3d/)
  … 2台以上のWebカメラでキャリブレ・同期録画・ランドマーク検出・三角測量を行うOSS。
  三角測量まわりの実装が参考になる。Blender出力は発展途上。

### 本プロジェクトの立ち位置（差別化）
先行OSSはコア機能（キャリブレ・三角測量・FBX）を持つが、いずれも
**「ブラウザUI + リアルタイムプレビュー + トリミングだけのシンプル編集 + ワンクリックFBX」**
という滑らかなUXは満たしていない。本プロジェクトは
**バックエンドのコアは先人に学び、UX/ブラウザUIで差別化する**方針で進める。



- **本体は MIT License。**
- FBX 出力で使う **Blender の `bpy` は GPL**。GPL の伝染を避けるため、
  **必ずサブプロセスとして外部呼び出し**する:
  ```bash
  blender --background --python server/scripts/build_fbx.py -- <args>
  ```
- サーバー本体（FastAPI 側）のコードに **`import bpy` を絶対に書かない**。
  `build_fbx.py` だけが Blender 内で実行される独立スクリプトで、本体とはファイル/標準入出力経由で疎結合にする。
- 依存ライブラリのライセンスを README に明記する（MediaPipe=Apache2.0, OpenCV=BSD, FastAPI=MIT 等）。

---

## 技術スタック

### フロントエンド
- **TypeScript + Vite**
- **@mediapipe/tasks-vision**（Pose Landmarker）
- 2つの `<video>` に2台のカメラを `getUserMedia({ deviceId })` でバインド
- 各フレームで2視点の 2D ランドマーク（33点 + visibility）を取得
- **リアルタイム3Dプレビュー**: Three.js で簡易スケルトンを表示（手順4）
- 録画開始時に **3秒カウントダウン**（手順5）
- 録画中はフレーム列をバッファし、停止時に **編集画面へ遷移**（手順6）
- 編集画面で **先頭・終端トリミング**（手順7）→ 確定範囲だけサーバーへ JSON で POST
- 画面構成の目安: `撮影画面`（プレビュー＋録画）/ `編集画面`（トリミング＋FBX出力）の2画面

### サーバー
- **Python 3.10+ / FastAPI / uvicorn**
- **OpenCV (`opencv-python`)** … キャリブレーション・三角測量
- **NumPy / SciPy** … 行列演算・フィルタリング
- エンドポイント（最低限）:
  - `POST /calibrate` … 両カメラのチェッカーボード検出画像群を受け、内部・外部パラメータを算出して保存
  - `POST /reconstruct` … 2視点のランドマーク列を受け、3D関節列を返す
  - `POST /export/fbx` … 3D関節列（またはreconstruct結果）を受け、Blenderを呼んでFBXを生成、ファイルを返す
  - `GET /health` … 動作確認

### FBX出力
- **Blender 4.0+ の `bpy`**（CLI `--background` で実行）
- `build_fbx.py` は引数で受け取った中間ファイル（3Dボーンアニメ用のJSON）を読み、
  アーマチュア生成 → キーフレーム打ち → `bpy.ops.export_scene.fbx()` で書き出す

---

## ディレクトリ構成（目標）

```
dualcam-mocap/
├── CLAUDE.md
├── README.md
├── LICENSE                      # MIT
├── frontend/
│   ├── package.json
│   ├── index.html
│   ├── vite.config.ts
│   └── src/
│       ├── main.ts              # UI配線・全体フロー（撮影↔編集の画面遷移）
│       ├── camera.ts            # 2台カメラの列挙・バインド
│       ├── pose.ts              # MediaPipe Pose Landmarker ラッパ
│       ├── preview3d.ts         # Three.js リアルタイム3Dスケルトン表示（手順4）
│       ├── recorder.ts          # カウントダウン・2視点フレームのバッファ・送信
│       ├── editor.ts            # トリミング編集画面（手順7）
│       └── types.ts             # 共有型定義
├── server/
│   ├── requirements.txt
│   ├── .env.example             # BLENDER_PATH など
│   ├── app/
│   │   ├── main.py              # FastAPI エントリ・ルーティング
│   │   ├── models.py            # Pydantic スキーマ（landmark, frame など）
│   │   └── core/
│   │       ├── calibration.py   # cv2.stereoCalibrate ラッパ・パラメータ保存/読込
│   │       ├── triangulate.py   # cv2.triangulatePoints で3D復元・簡易スムージング
│   │       └── skeleton.py      # MediaPipe 33点 → ボーン親子構造・回転計算
│   └── scripts/
│       └── build_fbx.py         # Blender内で実行されるFBX生成スクリプト（独立）
├── tests/
│   ├── test_triangulate.py      # 合成データで三角測量を検証
│   └── fixtures/                # ダミー2視点ランドマーク
└── docs/
    └── CALIBRATION.md           # キャリブレーション手順（チェッカーボード）
```

---

## データ形式（モジュール間の契約）

### 1フレームのランドマーク（1視点）
```json
{
  "t": 0.0333,
  "landmarks": [
    { "x": 0.51, "y": 0.42, "z": -0.1, "visibility": 0.98 }
    // ... MediaPipe Pose の 33 点。x,y は 0..1 正規化座標
  ]
}
```

### サーバーへの reconstruct リクエスト
```json
{
  "fps": 30,
  "left":  [ /* frame, frame, ... */ ],
  "right": [ /* frame, frame, ... */ ]
}
```

### reconstruct のレスポンス / FBX入力（3D）
```json
{
  "fps": 30,
  "joints": ["nose", "left_shoulder", ...],   // 33点の名前
  "frames": [
    { "t": 0.0, "points": [[x,y,z], ...] }     // メートル単位・カメラ基準座標
  ]
}
```

---

## MediaPipe Pose の関節 → ボーン対応

MediaPipe Pose は 33 ランドマーク。FBX のアーマチュアにするには親子関係が要る。
`skeleton.py` で以下のような階層を定義する（Unity humanoid に寄せると後段が楽）:

```
hips (左右の腰の中点)
├── spine → chest → neck → head
├── left_shoulder → left_elbow → left_wrist
├── right_shoulder → right_elbow → right_wrist
├── left_hip → left_knee → left_ankle
└── right_hip → right_knee → right_ankle
```

- MediaPipe には hips/spine/neck の明示的な点が無いので、肩・腰の中点から**合成**する
- ボーンの「回転」は、親→子の方向ベクトルから算出（FBXはローカル回転で持つのが素直）
- 最初は **位置ベースの素朴な実装でOK**。回転の厳密さは後回しでいい

---

## 実装方針・注意

### 実装順（推奨）
1. `server/core/triangulate.py` + `tests/test_triangulate.py`
   （合成3D点を2視点に投影 → 三角測量で復元 → 元に戻るか検証）
2. `server/core/calibration.py`（チェッカーボードのステレオキャリブレ）
3. `server/core/skeleton.py`（33点 → ボーン階層・回転）
4. `server/scripts/build_fbx.py`（Blenderでアーマチュア生成・FBX書き出し）
5. `server/app/main.py`（エンドポイント結線）
6. `frontend/`（カメラ・MediaPipe・録画・送信・ダウンロード）
7. 結合テスト

### ダミーデータ経路（実機が無くても回せるように）
- 合成した3D歩行モーション等を2台の仮想カメラに投影してランドマーク列を作り、
  `reconstruct → export/fbx` まで通せるテストを必ず用意する。
- これがあると実機が無い開発機でもエンドツーエンドが検証できる。

### 精度まわり（土台では深入りしない、TODOコメントで残す）
- ジッタ除去（One Euro Filter など）→ TODO
- visibility が低い点の補間 → TODO
- 床の推定・ルートモーションの安定化 → TODO

### やらないこと（スコープ外）
- 複数人トラッキング
- 公開サーバー / 認証 / 課金
- 手指の細かいトラッキング（必要なら後で MediaPipe Holistic に拡張）

---

## コーディング規約

- TypeScript: strict モード。`any` を避ける
- Python: 型ヒント必須。`ruff` で整形を想定
- コメントは「なぜそうするか」を日本語で簡潔に
- 各モジュール冒頭に役割を1〜3行で書く
- 他人が clone してすぐ動かせることを最優先（README のセットアップ手順を必ず最新に保つ）

## 完了の定義（このフェーズのゴール）

- [ ] `tests/test_triangulate.py` が通る（合成データで3D復元が誤差内）
- [ ] ダミーデータで `reconstruct → export/fbx` が通り、FBXファイルが生成される
- [ ] 生成FBXが Blender で開ける（ボーンとアニメが入っている）
- [ ] フロントが2台のカメラを表示し、MediaPipe の検出が両方に出る
- [ ] **リアルタイム3Dプレビューが表示される（手順4）**
- [ ] **録画ボタンで3秒カウントダウン後に録画が始まる（手順5）**
- [ ] **録画終了で編集画面に遷移し、先頭・終端トリミングができる（手順6・7）**
- [ ] **完了ボタンでFBXがダウンロードできる。必要なら出力オプションを選べる（手順8）**
- [ ] 録画 → サーバー送信 → FBXダウンロード の一周が動く
- [ ] README どおりに他人がセットアップできる
- [ ] 起動がコマンド一発で済む（手順1）
