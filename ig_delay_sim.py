"""車載IG連動 遅延ON/OFF回路シミュレーターのTkinter GUI。

回路の計算はcircuit_simulation.pyに任せ、ここでは表示と操作を扱う。
"""

import math
import platform
import tkinter as tk
from tkinter import ttk

from circuit_simulation import (
    HISTORY_WINDOW_S,
    TL431_REF_CLAMP_V,
    TL431_MIN_CATHODE_CURRENT_A,
    CircuitSimulation,
    fast_on_vr_resistance,
)


# 回路図のパーツをクリックした時に表示する解説。キーはパーツの識別子と共通。
PARTS_INFO = {
    "IG": {
        "title": "IG（イグニッション電源入力）",
        "spec": "13.8V（想定） / OFF時はオープンまたはGND",
        "role": "車のキーON/ACCに連動する制御信号の入力元です。",
        "note": (
            "車載環境ではIG OFF時に他の電装品経由でGNDへ落ちる場合があり、"
            "GNDに落ちる設定ではR1とR2の両方で放電します。"
        ),
    },
    "R1": {
        "title": "R1（充電用抵抗）",
        "spec": "100kΩ / 1/4W（0.25W）",
        "role": "IGが入ったときにC1へ流れ込む電流を制限し、ONまでの遅延時間を作ります。",
        "note": "R2との分圧（100kΩ : 100kΩ）を形成します。TL431のREFクランプやRsの有無で、C1の最終電圧は変わります。",
    },
    "FAST_ON": {
        "title": "高速ON回路（Da・Ra・Rb・VR・Db）",
        "spec": "Ra 15kΩ / Rb 10kΩ / VR 250kΩ Aカーブ / Da・Db 1N4148等",
        "role": "IG ON時だけC1を素早く充電し、OFF遅延を変えずにON遅延を短くします。",
        "note": (
            "IG→Da→Ra→分圧点→VR→Db→C1と接続し、分圧点とGNDの間にRbを入れます。"
            "Da・Dbの帯側はC1側です。"
            "C1が約4.5Vで充電が止まり、IG OFF時は逆流しません。"
            "VRを大きくするとONが遅くなります（C1=220μF・直結で約0.9〜4.6秒）。"
        ),
    },
    "D_fast": {
        "title": "D_fast（高速放電ダイオード：オプション）",
        "spec": "小信号ダイオード（1N4148など）",
        "role": "IGがGNDに落ちた際、C1の電荷をR1をバイパスして速く逃がします。",
        "note": "カソード（帯側）をIG側、アノードをC1/REF側に接続します。有効時はIGラインがGNDへ落ちる前提の動作です。",
    },
    "C1": {
        "title": "C1（遅延用電解コンデンサ）",
        "spec": "220μF（可変100〜470μF） / 耐圧16V〜25V / 105℃品",
        "role": "電荷をゆっくり溜めてゆっくり放出することで、ON/OFFの遅延時間を生み出す心臓部です。",
        "note": "車内は高温になるため85℃品ではなく必ず105℃品を選定してください。極性あり（＋をタイマーノード側、−をGND側）。",
    },
    "R2": {
        "title": "R2（分圧・放電用抵抗）",
        "spec": "100kΩ / 1/4W（0.25W）",
        "role": "R1と組んでREFの最終電圧を決め、IG OFF時にはC1の電荷をGNDへゆっくり逃がします。",
        "note": "IGがオープンならR2、GNDに落ちるならR1とR2の並列でC1が放電します。RsありではREF側にも電流経路があります。",
    },
    "TL431": {
        "title": "TL431（シャントレギュレータ）",
        "spec": "基準電圧 2.5V / 最小動作電流 1mA（TO-92等）",
        "role": "REF入力と内部基準を比較し、カソード電流を制御します。",
        "note": (
            f"比較動作中のREF上限を約{TL431_REF_CLAMP_V:.1f}Vとしてモデル化しています。"
            "SNVAA58とTI E2Eの説明に基づく近似で、実際の上限はK電圧・電流・型番に依存します。"
            "モデルのREF入力電流は最大値を使った定電流近似です。"
            "ピン配列（REF / A / K）と型番別の入力条件を確認してください。"
        ),
    },
    "R3": {
        "title": "R3（ゲートプルアップ抵抗）",
        "spec": "10kΩ（安定重視なら4.7kΩ） / 1/4W",
        "role": "待機中（TL431 OFF時）にP-MOSFETのゲートを+Bと同電位に引き上げ、確実にOFFを保ちます。",
        "note": (
            "この表示・計算ではR3=10kΩです。TL431電流は+B、R3、ゲート電圧で変わります。"
            "本シミュレーターのゲート電流は理想化した概算です。"
        ),
    },
    "ZD": {
        "title": "ZD（ゲート保護ツェナーダイオード）",
        "spec": "12V / 0.5W〜1W",
        "role": "ソース−ゲート間の過大な電圧を抑えるために接続します。",
        "note": (
            "カソード（帯側）を+B（ソース側）、アノードをゲート側に接続します。"
            "Rkがある場合、モデルではVGSを12Vに制限し、ZD電流も推定します。"
            "サージ時のVGSと抵抗・ZDの定格は実部品で確認してください。"
        ),
    },
    "Rk": {
        "title": "Rk（ゲート・TL431間の直列抵抗）",
        "spec": "シミュレーション比較値 1kΩ",
        "role": "ゲート・R3・ZDの接続点とTL431カソードの間に入り、ZD電流を制限します。",
        "note": (
            "R3=10kΩ、TL431 K=2V、ZD=12Vの理想近似で電流・VGSを計算します。"
            "1kΩでは+B=35V時のRk損失は約0.44Wとなるため、実機で定格を確認してください。"
        ),
    },
    "Rs": {
        "title": "Rs（C1–REF間の直列抵抗）",
        "spec": "シミュレーション比較値 100kΩ",
        "role": "C1電圧とTL431 REF電圧を分け、REFクランプ中もC1が充電できるモデルにします。",
        "note": (
            "モデルではIREFを最大4μA、REFクランプを約2.7Vと仮定します。"
            "これらは品番・動作条件に依存する簡易モデル値です。"
        ),
    },
    "MOSFET": {
        "title": "P-MOSFET（ハイサイド主スイッチ）",
        "spec": "耐圧40V〜60V / 低ON抵抗（数十mΩ以下）",
        "role": "ゲートがソース（+B）より十分に下がると導通し、昇降圧DC-DCへ大電流を供給します。",
        "note": "流す電流が大きいほど発熱するため、ON抵抗（Rds(on)）の小さいものを選びます。+B側には必ずヒューズを入れてください。",
    },
    "DCDC": {
        "title": "昇降圧DC-DCコンバータ（負荷）",
        "spec": "出力段（+B経由で電力供給）",
        "role": "P-MOSFETがONになったときだけ電力が供給され、後段の機器を駆動します。",
        "note": "P-MOSFETのドレイン端子へ接続します。",
    },
}


class DelayCircuitSimulator:
    """回路図・操作パネル・波形を表示し、計算モデルを駆動するGUI。"""
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("車載IG連動 遅延ON/OFF回路シミュレーター（TL431 + P-MOSFET）")
        self.root.geometry("1140x750")
        self.root.minsize(1040, 725)

        # OSごとの見やすいフォント設定
        sys_name = platform.system()
        if sys_name == "Windows":
            self.font_family = "Yu Gothic UI"
        elif sys_name == "Darwin":
            self.font_family = "Hiragino Sans"
        else:
            self.font_family = "Sans"

        # 計算モデルと、その初期値に合わせた画面入力用の変数
        self.circuit = CircuitSimulation()
        self.c1_uf = tk.DoubleVar(value=self.circuit.c1_uf)
        self.fast_discharge = tk.BooleanVar(value=self.circuit.fast_discharge)
        self.fast_on = tk.BooleanVar(value=self.circuit.fast_on)
        # VRの回転位置（0〜100%）
        self.fast_on_vr = tk.DoubleVar(value=0.0)
        self.gate_resistor_enabled = tk.BooleanVar(
            value=self.circuit.gate_resistor_enabled
        )
        self.ref_series_resistor = tk.BooleanVar(
            value=self.circuit.ref_series_resistor
        )
        self.ig_off_mode = tk.StringVar(value=self.circuit.ig_off_mode)
        self.speed_mult = tk.DoubleVar(value=5.0)
        self.selected_part = "TL431"

        # 波形グラフに表示する時間幅（秒）
        self.window_sec = HISTORY_WINDOW_S

        # 状態に応じて色を変えるための、パーツと配線のキャンバス要素ID
        self.part_shapes = {}
        self.wire_items = {}

        self._build_ui()
        self._draw_schematic_base()
        self._select_part("TL431")
        self._update_schematic_visuals()
        self._update_status_labels()
        self._update_tau_label()
        self._draw_waveform()

        # シミュレーションループ開始（33ms間隔 ≒ 30FPS）
        self.dt_real = 0.033
        self.root.after(int(self.dt_real * 1000), self._tick)

    def _build_ui(self):
        """回路図、動作モニター、解説、操作パネル、波形の各領域を配置する。"""
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        main_frame = ttk.Frame(self.root, padding=10)
        main_frame.pack(fill=tk.BOTH, expand=True)

        # ===== 上段：回路図（左）＋ 詳細＆ステータス（右） =====
        top_frame = ttk.Frame(main_frame)
        top_frame.pack(fill=tk.BOTH, expand=True)

        # 左：回路図キャンバス
        schematic_box = ttk.LabelFrame(
            top_frame, text="インタラクティブ回路図（各パーツをクリックで詳細表示）", padding=6
        )
        schematic_box.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 8))

        self.sch_canvas = tk.Canvas(
            schematic_box, width=690, height=345, bg="#161b22", highlightthickness=0
        )
        self.sch_canvas.pack(fill=tk.BOTH, expand=True)

        # 右：リアルタイム状態 ＋ パーツ解説
        right_panel = ttk.Frame(top_frame, width=390)
        right_panel.pack(side=tk.RIGHT, fill=tk.Y)
        right_panel.pack_propagate(False)

        # リアルタイム計測値ボックス
        status_box = ttk.LabelFrame(right_panel, text="リアルタイム動作モニター", padding=8)
        status_box.pack(fill=tk.X, pady=(0, 8))

        self.lbl_time = ttk.Label(
            status_box, text="経過時間: 0.0 秒", font=(self.font_family, 10, "bold")
        )
        self.lbl_time.grid(row=0, column=0, sticky="w", padx=4, pady=2)

        self.lbl_vref = ttk.Label(
            status_box, text="C1: 0.00 V / REF: 0.00 V",
            font=(self.font_family, 9, "bold"), wraplength=190,
        )
        self.lbl_vref.grid(row=0, column=1, sticky="w", padx=10, pady=2)

        self.lbl_vgate = ttk.Label(
            status_box, text="ゲート電圧: 13.80 V", font=(self.font_family, 10)
        )
        self.lbl_vgate.grid(row=1, column=0, sticky="w", padx=4, pady=2)

        self.lbl_tl431 = ttk.Label(
            status_box, text="TL431: OFF", font=(self.font_family, 10, "bold")
        )
        self.lbl_tl431.grid(row=1, column=1, sticky="w", padx=10, pady=2)

        self.lbl_vgs = ttk.Label(status_box, text="VGS: 0.00 V", font=(self.font_family, 9))
        self.lbl_vgs.grid(row=2, column=0, sticky="w", padx=4, pady=2)
        self.lbl_currents = ttk.Label(
            status_box,
            text="I_K / I_ZD: 0.00 / 0.00 mA",
            font=(self.font_family, 9),
            wraplength=180,
        )
        self.lbl_currents.grid(row=2, column=1, sticky="w", padx=10, pady=2)

        self.lbl_out = tk.Label(
            status_box,
            text="DC-DC 出力: OFF (0.0V)",
            font=(self.font_family, 11, "bold"),
            bg="#30363d",
            fg="#c9d1d9",
            pady=4,
        )
        self.lbl_out.grid(row=3, column=0, columnspan=2, sticky="ew", padx=4, pady=(6, 2))
        status_box.columnconfigure(0, weight=1)
        status_box.columnconfigure(1, weight=1)

        # パーツ解説ボックス
        info_box = ttk.LabelFrame(right_panel, text="選択パーツの解説", padding=8)
        info_box.pack(fill=tk.BOTH, expand=True)

        self.lbl_part_title = ttk.Label(
            info_box, text="", font=(self.font_family, 11, "bold"), foreground="#1f6feb"
        )
        self.lbl_part_title.pack(anchor="w")

        self.lbl_part_spec = ttk.Label(
            info_box, text="", font=(self.font_family, 9, "bold"), foreground="#57606a"
        )
        self.lbl_part_spec.pack(anchor="w", pady=(2, 6))

        self.txt_part_desc = tk.Text(
            info_box,
            wrap=tk.WORD,
            font=(self.font_family, 9),
            bg="#f6f8fa",
            fg="#24292f",
            relief=tk.FLAT,
            padx=6,
            pady=6,
            height=9,
        )
        self.txt_part_desc.pack(fill=tk.BOTH, expand=True)
        self.txt_part_desc.config(state=tk.DISABLED)

        # ===== 下段：操作パネル（左）＋ 波形グラフ（右） =====
        bottom_frame = ttk.Frame(main_frame)
        bottom_frame.pack(fill=tk.BOTH, expand=False, pady=(10, 0))

        # 左：操作パネル
        ctrl_box = ttk.LabelFrame(bottom_frame, text="コントロール", padding=6, width=320)
        ctrl_box.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 8))
        ctrl_box.pack_propagate(False)

        # IGスイッチ
        self.btn_ig = tk.Button(
            ctrl_box,
            text="IG スイッチ: OFF（クリックでON）",
            font=(self.font_family, 11, "bold"),
            bg="#da3633",
            fg="white",
            activebackground="#b62324",
            activeforeground="white",
            relief=tk.FLAT,
            pady=4,
            cursor="hand2",
            command=self._toggle_ig,
        )
        self.btn_ig.pack(fill=tk.X, pady=(0, 6))

        # C1容量スライダー
        c1_header = ttk.Frame(ctrl_box)
        c1_header.pack(fill=tk.X)
        ttk.Label(c1_header, text="C1 容量:", font=(self.font_family, 9, "bold")).pack(
            side=tk.LEFT
        )
        self.lbl_c1_val = ttk.Label(
            c1_header, text="220 μF", font=(self.font_family, 9, "bold"), foreground="#1f6feb"
        )
        self.lbl_c1_val.pack(side=tk.RIGHT)

        self.scale_c1 = ttk.Scale(
            ctrl_box,
            from_=100,
            to=470,
            orient=tk.HORIZONTAL,
            variable=self.c1_uf,
            command=self._on_c1_change,
        )
        self.scale_c1.pack(fill=tk.X, pady=(2, 4))

        # ON/OFF遅延の目安
        self.lbl_tau_est = ttk.Label(
            ctrl_box,
            text="目安: ON/OFF遅延を計算中",
            font=(self.font_family, 8),
            foreground="#57606a",
            wraplength=300,
        )
        self.lbl_tau_est.pack(anchor="w", pady=(0, 1))

        # ゲート直列抵抗Rkの有無
        gate_options = ttk.Frame(ctrl_box)
        gate_options.pack(fill=tk.X, pady=(0, 2))
        ttk.Label(
            gate_options, text="ゲート抵抗:", font=(self.font_family, 9, "bold")
        ).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Radiobutton(
            gate_options,
            text="対策なし",
            value=False,
            variable=self.gate_resistor_enabled,
            command=self._on_circuit_options_change,
        ).pack(side=tk.LEFT)
        ttk.Radiobutton(
            gate_options,
            text="Rk 1kΩ",
            value=True,
            variable=self.gate_resistor_enabled,
            command=self._on_circuit_options_change,
        ).pack(side=tk.LEFT)

        # C1–REF間の直列抵抗Rsの有無
        ref_options = ttk.Frame(ctrl_box)
        ref_options.pack(fill=tk.X, pady=(0, 2))
        ttk.Label(
            ref_options, text="C1–REF:", font=(self.font_family, 9, "bold")
        ).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Radiobutton(
            ref_options,
            text="直結",
            value=False,
            variable=self.ref_series_resistor,
            command=self._on_circuit_options_change,
        ).pack(side=tk.LEFT)
        ttk.Radiobutton(
            ref_options,
            text="Rs 100kΩ",
            value=True,
            variable=self.ref_series_resistor,
            command=self._on_circuit_options_change,
        ).pack(side=tk.LEFT)

        # IG OFF時の入力状態（オープン／GND）
        discharge_options = ttk.Frame(ctrl_box)
        discharge_options.pack(fill=tk.X, pady=(0, 2))
        ttk.Label(
            discharge_options, text="IG OFF時:", font=(self.font_family, 9, "bold")
        ).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Radiobutton(
            discharge_options,
            text="オープン",
            value="open",
            variable=self.ig_off_mode,
            command=self._on_circuit_options_change,
        ).pack(side=tk.LEFT)
        ttk.Radiobutton(
            discharge_options,
            text="GNDに落ちる",
            value="ground",
            variable=self.ig_off_mode,
            command=self._on_circuit_options_change,
        ).pack(side=tk.LEFT)

        # 高速ON回路と高速放電ダイオード
        fast_options = ttk.Frame(ctrl_box)
        fast_options.pack(fill=tk.X)
        ttk.Checkbutton(
            fast_options,
            text="高速ON回路",
            variable=self.fast_on,
            command=self._on_circuit_options_change,
        ).pack(side=tk.LEFT)
        self.chk_fast = ttk.Checkbutton(
            fast_options,
            text="高速放電（GND時）",
            variable=self.fast_discharge,
            command=self._on_fast_toggle,
        )
        self.chk_fast.pack(side=tk.LEFT, padx=(8, 0))

        # ON遅延を調整するVR（高速ON回路が有効な時だけ操作できる）
        vr_frame = ttk.Frame(ctrl_box)
        vr_frame.pack(fill=tk.X)
        ttk.Label(
            vr_frame, text="ON遅延 VR:", font=(self.font_family, 9, "bold")
        ).pack(side=tk.LEFT)
        self.lbl_vr_val = ttk.Label(
            vr_frame, text="0 kΩ", width=8, anchor="e",
            font=(self.font_family, 9, "bold"), foreground="#1f6feb",
        )
        self.lbl_vr_val.pack(side=tk.RIGHT)
        self.scale_vr = ttk.Scale(
            vr_frame,
            from_=0,
            to=100,
            orient=tk.HORIZONTAL,
            variable=self.fast_on_vr,
            command=self._on_vr_change,
        )
        self.scale_vr.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=4)

        # 再生速度
        speed_frame = ttk.Frame(ctrl_box)
        speed_frame.pack(fill=tk.X)
        ttk.Label(speed_frame, text="シミュレーション速度:", font=(self.font_family, 9)).pack(
            side=tk.LEFT
        )
        for label, val in [("1x", 1.0), ("5x", 5.0), ("10x", 10.0)]:
            ttk.Radiobutton(
                speed_frame, text=label, value=val, variable=self.speed_mult
            ).pack(side=tk.LEFT, padx=4)

        # リセットボタン
        ttk.Button(ctrl_box, text="リセット（0V・初期状態へ）", command=self._reset_sim).pack(
            fill=tk.X
        )

        # 右：リアルタイム波形キャンバス
        wave_box = ttk.LabelFrame(
            bottom_frame, text="C1・REF電圧推移 ＆ 出力ON区間（直近60秒）", padding=6
        )
        wave_box.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True)

        self.wave_canvas = tk.Canvas(
            wave_box, width=760, height=275, bg="#0d1117", highlightthickness=0
        )
        self.wave_canvas.pack(fill=tk.BOTH, expand=True)

    # ==========================================================
    # 回路図のベース描画
    # ==========================================================
    def _draw_schematic_base(self):
        """回路図の配線とパーツを描画し、後で更新する要素のIDを保持する。"""
        c = self.sch_canvas

        # ブロック枠
        c.create_rectangle(
            14, 14, 358, 332, outline="#30363d", dash=(4, 4), width=1.5, fill="#1b222c"
        )
        c.create_text(
            24, 26, text="① タイマー制御部", anchor="w",
            fill="#8b949e", font=(self.font_family, 9, "bold")
        )

        c.create_rectangle(
            372, 14, 676, 332, outline="#30363d", dash=(4, 4), width=1.5, fill="#1b222c"
        )
        c.create_text(
            382, 26, text="② 電源スイッチ・保護部", anchor="w",
            fill="#8b949e", font=(self.font_family, 9, "bold")
        )

        # --- 配線（後で色を変えるためIDを保持） ---
        # IG -> R1
        self.wire_items["ig_in"] = [
            c.create_line(58, 108, 98, 108, width=2.5, fill="#484f58"),
        ]
        # 高速放電ダイオード並列配線
        self.wire_items["d_fast"] = [
            c.create_line(80, 108, 80, 62, 104, 62, width=2, fill="#30363d", dash=(3, 3)),
            c.create_line(162, 62, 184, 62, 184, 108, width=2, fill="#30363d", dash=(3, 3)),
        ]
        # 高速ON回路の並列配線（R1の下側）とGNDへの接続
        self.wire_items["fast_on"] = [
            c.create_line(72, 108, 72, 168, 84, 168, width=2, fill="#30363d"),
            c.create_line(164, 168, 174, 168, 174, 108, width=2, fill="#30363d"),
            c.create_line(124, 192, 124, 300, width=2, fill="#30363d"),
        ]
        # R1 -> C1/R2の接続点 -> Rs -> TL431 REF
        self.wire_items["ref_node"] = [
            c.create_line(168, 108, 274, 108, width=2.5, fill="#484f58"),
            c.create_line(205, 108, 205, 168, width=2.5, fill="#484f58"),
            c.create_line(255, 108, 255, 168, width=2.5, fill="#484f58"),
            c.create_line(274, 108, 274, 142, width=2.5, fill="#484f58"),
            c.create_line(274, 162, 274, 228, 288, 228, width=2.5, fill="#484f58"),
        ]
        # GND配線
        self.wire_items["gnd"] = [
            c.create_line(205, 240, 205, 300, width=2.5, fill="#6e7681"),
            c.create_line(255, 240, 255, 300, width=2.5, fill="#6e7681"),
            c.create_line(316, 260, 316, 300, width=2.5, fill="#6e7681"),
            c.create_line(45, 300, 345, 300, width=2.5, fill="#6e7681"),
        ]
        c.create_text(
            45, 314, text="GND (0V)", anchor="w",
            fill="#8b949e", font=(self.font_family, 9, "bold")
        )

        # +B 常時電源ライン
        self.wire_items["plus_b"] = [
            c.create_line(402, 65, 580, 65, width=3, fill="#f85149"),
            c.create_line(435, 65, 435, 86, width=2.5, fill="#f85149"),
            c.create_line(495, 65, 495, 86, width=2.5, fill="#f85149"),
            c.create_line(580, 65, 580, 86, width=3, fill="#f85149"),
        ]

        # Rkは、ゲート・ZD・R3の接続点とTL431カソードの間に入る。
        self.wire_items["gate"] = [
            c.create_line(316, 196, 316, 162, 347, 162, width=2.5, fill="#f85149"),
            c.create_line(367, 162, 545, 162, width=2.5, fill="#f85149"),
            c.create_line(435, 142, 435, 162, width=2.5, fill="#f85149"),
            c.create_line(495, 142, 495, 162, width=2.5, fill="#f85149"),
        ]

        # ドレイン -> DC-DC出力ライン
        self.wire_items["output"] = [
            c.create_line(580, 186, 580, 232, width=3.5, fill="#484f58"),
        ]

        # 接続点ドット
        for x, y in [(205, 108), (255, 108), (435, 65), (495, 65), (435, 162), (495, 162)]:
            c.create_oval(x - 3.5, y - 3.5, x + 3.5, y + 3.5, fill="#c9d1d9", outline="")

        # --- 各パーツ（クリック可能） ---
        # IG 入力端子
        self._make_part_box("IG", 24, 92, 62, 124, "IG", "#21262d")
        # R1
        self._make_part_box("R1", 98, 92, 168, 124, "R1\n100kΩ", "#21262d")
        # D_fast
        self._make_part_box("D_fast", 104, 46, 162, 78, "◀| D_fast", "#161b22")
        # 高速ON回路
        self._make_part_box("FAST_ON", 84, 144, 164, 192, "高速ON回路\nVR 0kΩ", "#161b22")
        self.txt_fast_on_label = c.find_withtag("label_FAST_ON")[0]
        # C1
        self._make_part_box("C1", 180, 168, 230, 240, "C1\n220μF", "#21262d")
        self.txt_c1_label = c.find_withtag("label_C1")[0]
        # R2
        self._make_part_box("R2", 236, 168, 274, 240, "R2\n100k", "#21262d")
        # RsはREFへの分岐だけに入り、C1とR2の接続点はその手前に残る。
        self._make_part_box("Rs", 264, 142, 284, 162, "Rs", "#21262d")
        self.txt_rs_value = c.create_text(
            304,
            152,
            text="直結",
            fill="#8b949e",
            font=(self.font_family, 8, "bold"),
            tags=("part_Rs",),
        )
        # TL431
        self._make_part_box("TL431", 288, 196, 344, 260, "TL431\n2.5V", "#21262d")
        c.create_text(294, 228, text="R", fill="#8b949e", font=(self.font_family, 7, "bold"))
        c.create_text(316, 203, text="K", fill="#8b949e", font=(self.font_family, 7, "bold"))
        c.create_text(316, 253, text="A", fill="#8b949e", font=(self.font_family, 7, "bold"))

        # +B ラベル
        c.create_oval(384, 52, 408, 78, fill="#da3633", outline="#ff7b72", width=1.5)
        c.create_text(
            396, 65, text="+B", fill="white", font=(self.font_family, 8, "bold")
        )

        # R3
        self._make_part_box("R3", 415, 86, 455, 142, "R3\n10kΩ", "#21262d")
        # ZD
        self._make_part_box("ZD", 473, 86, 517, 142, "ZD\n12V", "#21262d")
        # Rk（TL431カソード側に入れる直列抵抗：オプション）
        self._make_part_box("Rk", 347, 153, 367, 171, "Rk", "#21262d")
        self.txt_rk_value = c.create_text(
            356, 180, text="直結", fill="#8b949e", font=(self.font_family, 7, "bold")
        )
        # P-MOSFET
        self._make_part_box("MOSFET", 545, 86, 622, 186, "P-MOS\nFET", "#21262d")
        c.create_text(580, 95, text="S", fill="#8b949e", font=(self.font_family, 8, "bold"))
        c.create_text(553, 162, text="G", fill="#8b949e", font=(self.font_family, 8, "bold"))
        c.create_text(580, 177, text="D", fill="#8b949e", font=(self.font_family, 8, "bold"))

        # 昇降圧DC-DC
        self._make_part_box("DCDC", 515, 232, 655, 294, "昇降圧 DC-DC\n(出力: OFF)", "#21262d")
        self.txt_dcdc_label = c.find_withtag("label_DCDC")[0]

        # C1電圧の表示。REF電圧は動作モニター側に表示する。
        self.txt_vref_badge = c.create_text(
            205, 148, text="0.00V", fill="#58a6ff", font=(self.font_family, 9, "bold")
        )

    def _make_part_box(self, key: str, x1: int, y1: int, x2: int, y2: int, text: str, fill: str):
        """クリックで解説を表示できるパーツの枠とラベルを作成する。

        keyはPARTS_INFOのキーと一致させる。
        """
        c = self.sch_canvas
        tag = f"part_{key}"
        rect = c.create_rectangle(
            x1, y1, x2, y2, fill=fill, outline="#58a6ff", width=1.5, tags=(tag,)
        )
        label = c.create_text(
            (x1 + x2) / 2,
            (y1 + y2) / 2,
            text=text,
            fill="#f0f6fc",
            font=(self.font_family, 8, "bold"),
            justify=tk.CENTER,
            tags=(tag, f"label_{key}"),
        )
        c.tag_bind(tag, "<Button-1>", lambda _, k=key: self._select_part(k))
        c.tag_bind(tag, "<Enter>", lambda _: c.config(cursor="hand2"))
        c.tag_bind(tag, "<Leave>", lambda _: c.config(cursor=""))
        self.part_shapes[key] = (rect, label)

    # ==========================================================
    # 操作イベント
    # ==========================================================
    def _select_part(self, key: str):
        """選択したパーツの解説を表示し、回路図上で強調する。"""
        self.selected_part = key
        info = PARTS_INFO[key]
        self.lbl_part_title.config(text=info["title"])
        self.lbl_part_spec.config(text=f"定格・目安: {info['spec']}")

        self.txt_part_desc.config(state=tk.NORMAL)
        self.txt_part_desc.delete("1.0", tk.END)
        self.txt_part_desc.insert(
            tk.END, f"【役割】\n{info['role']}\n\n【選定・配線の注意点】\n{info['note']}"
        )
        self.txt_part_desc.config(state=tk.DISABLED)
        self._update_schematic_visuals()

    def _toggle_ig(self):
        """IGのON/OFFを切り替え、ボタンと回路図の表示に反映する。"""
        self.circuit.ig_on = not self.circuit.ig_on
        if self.circuit.ig_on:
            self.btn_ig.config(
                text="IG スイッチ: ON（クリックでOFF）",
                bg="#238636",
                activebackground="#2ea043",
            )
        else:
            self.btn_ig.config(
                text="IG スイッチ: OFF（クリックでON）",
                bg="#da3633",
                activebackground="#b62324",
            )
        self._update_schematic_visuals()

    def _on_c1_change(self, _=None):
        """C1容量の変更をモデル、表示、遅延の目安に反映する。"""
        c_uf = round(self.c1_uf.get())
        self.circuit.c1_uf = self.c1_uf.get()
        self.lbl_c1_val.config(text=f"{c_uf} μF")
        self.sch_canvas.itemconfig(self.txt_c1_label, text=f"C1\n{c_uf}μF")
        self._update_tau_label()

    def _on_vr_change(self, _=None):
        """VRの回転位置を抵抗値に換算し、モデル、表示、遅延の目安に反映する。"""
        self.circuit.fast_on_vr_ohm = fast_on_vr_resistance(
            self.fast_on_vr.get() / 100.0
        )
        vr_kohm = self.circuit.fast_on_vr_ohm / 1000.0
        self.lbl_vr_val.config(text=f"{vr_kohm:.0f} kΩ")
        self.sch_canvas.itemconfig(
            self.txt_fast_on_label, text=f"高速ON回路\nVR {vr_kohm:.0f}kΩ"
        )
        self._update_tau_label()

    def _on_fast_toggle(self):
        """高速放電ダイオードの有無をモデルと表示に反映する。"""
        self.circuit.fast_discharge = self.fast_discharge.get()
        self._update_tau_label()
        self._update_schematic_visuals()

    def _on_circuit_options_change(self):
        """Rk・Rs・IG OFF状態の選択をモデルと表示に反映する。"""
        self.circuit.gate_resistor_enabled = self.gate_resistor_enabled.get()
        self.circuit.ref_series_resistor = self.ref_series_resistor.get()
        self.circuit.ig_off_mode = self.ig_off_mode.get()
        self.circuit.fast_on = self.fast_on.get()
        self.scale_vr.state(["!disabled" if self.circuit.fast_on else "disabled"])
        self._update_tau_label()
        self._update_schematic_visuals()
        self._update_status_labels()

    def _update_tau_label(self):
        """現在の回路条件から、ON/OFF遅延の目安を更新する。"""
        self.circuit.c1_uf = self.c1_uf.get()
        t_on, t_off = self.circuit.estimate_delays()
        discharge = "オープン" if self.circuit.ig_off_mode == "open" else "GND"
        t_off_str = f"{discharge} 約{t_off:.1f}秒"
        if self.circuit.fast_discharge and self.circuit.ig_off_mode == "ground":
            t_off_str += "（高速放電）"

        self.lbl_tau_est.config(
            text=f"定電流近似: ON約{t_on:.1f}秒 / OFF {t_off_str}"
        )

    def _reset_sim(self):
        """動作状態と波形を初期化する（回路オプションの選択は維持する）。"""
        self.circuit.reset()
        self.btn_ig.config(
            text="IG スイッチ: OFF（クリックでON）",
            bg="#da3633",
            activebackground="#b62324",
        )
        self._update_schematic_visuals()
        self._draw_waveform()

    # ==========================================================
    # 物理シミュレーション更新
    # ==========================================================
    def _tick(self):
        """再生速度に応じてモデルを1ステップ進め、画面を更新して次回を予約する。"""
        dt_sim = self.dt_real * self.speed_mult.get()
        self.circuit.c1_uf = self.c1_uf.get()
        self.circuit.fast_discharge = self.fast_discharge.get()
        self.circuit.advance(dt_sim)

        # 画面更新
        self._update_status_labels()
        self._update_schematic_visuals()
        self._draw_waveform()

        self.root.after(int(self.dt_real * 1000), self._tick)

    def _update_status_labels(self):
        """動作モニターの電圧・電流・ON/OFF表示を更新する。"""
        self.lbl_time.config(text=f"経過時間: {self.circuit.sim_time:.1f} 秒")
        self.lbl_vref.config(
            text=f"C1: {self.circuit.v_c1:.2f} V\nREF: {self.circuit.v_ref:.2f} V"
        )
        self.lbl_vgate.config(text=f"ゲート電圧: {self.circuit.v_gate:.2f} V")
        self.lbl_vgs.config(text=f"VGS: {self.circuit.v_gs:.2f} V")

        def current_text(current, undefined_text):
            """電流をmA表記にする。モデルで定義できない（None）場合は代替文を返す。"""
            if current is None:
                return undefined_text
            return f"{current * 1000:.2f}mA"

        self.lbl_currents.config(
            text=(
                f"I_K {current_text(self.circuit.tl431_current_a, '未定義')} / "
                f"I_ZD {current_text(self.circuit.zener_current_a, '外部制限なし')}"
            )
        )
        # 最小カソード電流を下回る場合は、動作条件を満たさないことを追記する。
        if (
            self.circuit.tl431_current_a is not None
            and self.circuit.tl431_current_a < TL431_MIN_CATHODE_CURRENT_A
        ):
            self.lbl_currents.config(
                text=f"{self.lbl_currents.cget('text')}（I_K<1mA）"
            )
        self.lbl_tl431.config(
            text="TL431: ON (導通)" if self.circuit.tl431_on else "TL431: OFF (遮断)",
            foreground="#238636" if self.circuit.tl431_on else "#57606a",
        )
        if self.circuit.mosfet_on:
            self.lbl_out.config(
                text=f"DC-DC 出力: ON ({self.circuit.v_bat:.1f}V 通電中)",
                bg="#238636",
                fg="white",
            )
        else:
            self.lbl_out.config(
                text="DC-DC 出力: OFF (0.0V)",
                bg="#30363d",
                fg="#c9d1d9",
            )

    def _update_schematic_visuals(self):
        """回路の状態と選択中のパーツに合わせて、回路図の色と文字を更新する。"""
        c = self.sch_canvas

        # 配線色の動的更新
        ig_color = "#f0883e" if self.circuit.ig_on else "#484f58"
        for item in self.wire_items["ig_in"]:
            c.itemconfig(item, fill=ig_color)

        # 高速放電ダイオードの表示切替
        d_fast_active = self.circuit.fast_discharge
        d_color = "#58a6ff" if (d_fast_active and not self.circuit.ig_on and self.circuit.v_ref > 0.05) else (
            "#8b949e" if d_fast_active else "#21262d"
        )
        for item in self.wire_items["d_fast"]:
            c.itemconfig(item, fill=d_color, dash=() if d_fast_active else (3, 3))

        # 高速ON回路の表示切替（IG ON中は橙）
        fast_on = self.circuit.fast_on
        fast_on_color = "#21262d"
        if fast_on:
            fast_on_color = ig_color if self.circuit.ig_on else "#8b949e"
        for item in self.wire_items["fast_on"]:
            c.itemconfig(item, fill=fast_on_color, dash=() if fast_on else (3, 3))

        # C1/REFノードの色（導通中は緑、充電・放電中は黄、ほぼ0Vなら灰）
        ref_color = "#3fb950" if self.circuit.tl431_on else ("#d29922" if self.circuit.v_ref > 0.1 else "#484f58")
        for item in self.wire_items["ref_node"]:
            c.itemconfig(item, fill=ref_color)

        # ゲートライン（OFF時は+Bで赤、ON時は引き下げられてシアン）
        gate_color = "#39c5cf" if self.circuit.tl431_on else "#f85149"
        for item in self.wire_items["gate"]:
            c.itemconfig(item, fill=gate_color)

        # 出力ライン
        out_color = "#3fb950" if self.circuit.mosfet_on else "#484f58"
        for item in self.wire_items["output"]:
            c.itemconfig(item, fill=out_color)

        # 各パーツの塗りつぶし＆選択枠ハイライト
        for key, (rect, label) in self.part_shapes.items():
            fill = "#21262d"
            text_color = "#f0f6fc"

            if key == "IG" and self.circuit.ig_on:
                fill = "#9e6a03"
            elif key == "D_fast":
                if not d_fast_active:
                    fill = "#161b22"
                    text_color = "#484f58"
                elif not self.circuit.ig_on and self.circuit.v_ref > 0.05:
                    fill = "#1f6feb"
            elif key == "FAST_ON" and not fast_on:
                fill = "#161b22"
                text_color = "#484f58"
            elif key == "TL431" and self.circuit.tl431_on:
                fill = "#238636"
            elif key == "MOSFET" and self.circuit.mosfet_on:
                fill = "#238636"
            elif key == "DCDC" and self.circuit.mosfet_on:
                fill = "#196c2e"

            if key == self.selected_part:
                outline = "#ffd33d"
                width = 3.0
            else:
                disabled = (key == "D_fast" and not d_fast_active) or (
                    key == "FAST_ON" and not fast_on
                )
                outline = "#30363d" if disabled else "#58a6ff"
                width = 1.5

            c.itemconfig(rect, fill=fill, outline=outline, width=width)
            c.itemconfig(label, fill=text_color)

        # テキスト更新
        c.itemconfig(
            self.txt_vref_badge,
            text=f"C1 {self.circuit.v_c1:.2f}V",
            fill="#3fb950" if self.circuit.tl431_on else "#58a6ff",
        )
        c.itemconfig(
            self.txt_dcdc_label,
            text=f"昇降圧 DC-DC\n(出力: {'ON ' + str(self.circuit.v_bat) + 'V' if self.circuit.mosfet_on else 'OFF'})",
        )
        c.itemconfig(
            self.txt_rk_value,
            text="1kΩ" if self.circuit.gate_resistor_enabled else "直結",
        )
        c.itemconfig(
            self.txt_rs_value,
            text="100kΩ" if self.circuit.ref_series_resistor else "直結",
        )

    # ==========================================================
    # 波形グラフ描画
    # ==========================================================
    def _draw_waveform(self):
        """直近の履歴から、C1・REFの電圧波形とMOSFETのON区間を再描画する。"""
        c = self.wave_canvas
        c.delete("all")

        w = max(c.winfo_width(), 720)
        h = max(c.winfo_height(), 240)
        pad_l, pad_r, pad_t, pad_b = 50, 20, 20, 32
        plot_w = w - pad_l - pad_r
        plot_h = h - pad_t - pad_b

        v_max = 8.0
        t_end = max(self.window_sec, self.circuit.sim_time)
        t_start = t_end - self.window_sec

        def tx(t: float) -> float:
            """時刻をキャンバスのX座標に変換する。"""
            return pad_l + ((t - t_start) / self.window_sec) * plot_w

        def ty(v: float) -> float:
            """電圧をキャンバスのY座標に変換する（表示範囲外は端に丸める）。"""
            clamped = max(0.0, min(v_max, v))
            return pad_t + plot_h * (1.0 - clamped / v_max)

        # 背景グリッド（横軸：電圧）
        for v in range(0, 9, 2):
            y = ty(v)
            c.create_line(pad_l, y, w - pad_r, y, fill="#21262d", width=1)
            c.create_text(
                pad_l - 8, y, text=f"{v}V", anchor="e",
                fill="#8b949e", font=(self.font_family, 8)
            )

        # 背景グリッド（縦軸：時間）
        first_tick = math.ceil(t_start / 10.0) * 10
        t_tick = first_tick
        while t_tick <= t_end:
            x = tx(t_tick)
            c.create_line(x, pad_t, x, h - pad_b, fill="#21262d", width=1)
            c.create_text(
                x, h - pad_b + 12, text=f"{int(t_tick)}s",
                fill="#8b949e", font=(self.font_family, 8)
            )
            t_tick += 10

        # MOSFET ON区間の背景ハイライト
        pts = [p for p in self.circuit.history if p[0] >= t_start]
        if len(pts) >= 2:
            # 履歴を走査し、ONからOFFまでの区間ごとに背景を塗る。
            on_start = None
            for t, _, _, is_on in pts:
                if is_on and on_start is None:
                    on_start = t
                elif not is_on and on_start is not None:
                    c.create_rectangle(
                        tx(on_start), pad_t, tx(t), h - pad_b,
                        fill="#122d1e", outline=""
                    )
                    on_start = None
            # 現在もONが続いている区間は、最新の点まで塗る。
            if on_start is not None:
                c.create_rectangle(
                    tx(on_start), pad_t, tx(pts[-1][0]), h - pad_b,
                    fill="#122d1e", outline=""
                )

        # 2.5V しきい値ライン
        y_th = ty(self.circuit.v_th)
        c.create_line(pad_l, y_th, w - pad_r, y_th, fill="#f85149", dash=(5, 4), width=1.5)
        c.create_text(
            w - pad_r - 4, y_th - 10, text="TL431 しきい値 (2.5V)",
            anchor="e", fill="#ff7b72", font=(self.font_family, 8, "bold")
        )

        # 波形カーブ
        if len(pts) >= 2:
            # C1電圧（青）
            coords = []
            for t, v, _, _ in pts:
                coords.extend([tx(t), ty(v)])
            c.create_line(*coords, fill="#58a6ff", width=2.5, smooth=False)

            # REF電圧（橙）
            ref_coords = []
            for t, _, v_ref, _ in pts:
                ref_coords.extend([tx(t), ty(v_ref)])
            c.create_line(*ref_coords, fill="#f0883e", width=1.8, smooth=False)
            # C1波形の現在点マーカー
            last_x, last_y = tx(pts[-1][0]), ty(pts[-1][1])
            c.create_oval(
                last_x - 4, last_y - 4, last_x + 4, last_y + 4,
                fill="#3fb950" if self.circuit.mosfet_on else "#58a6ff",
                outline="white",
                width=1.5,
            )

        # 外枠
        c.create_rectangle(pad_l, pad_t, w - pad_r, h - pad_b, outline="#30363d", width=1.5)

        # 凡例
        c.create_text(
            pad_l + 8, pad_t + 10,
            text="■ 青: C1   ■ 橙: REF   ■ 緑背景: MOSFET ON",
            anchor="w",
            fill="#c9d1d9",
            font=(self.font_family, 8),
        )


def main():
    """ウィンドウを作成してアプリを起動する。"""
    root = tk.Tk()
    DelayCircuitSimulator(root)
    root.mainloop()


if __name__ == "__main__":
    main()
