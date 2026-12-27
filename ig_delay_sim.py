import math
import platform
import tkinter as tk
from tkinter import ttk

from circuit_simulation import CircuitSimulation


PARTS_INFO = {
    "IG": {
        "title": "IG（イグニッション電源入力）",
        "spec": "13.8V（エンジン稼働時想定） / OFF時は開放",
        "role": "車のキーON/ACCに連動する制御信号の入力元です。",
        "note": (
            "車載環境ではIG OFF時に他の電装品経由でGNDへ落ちる場合があり、"
            "その場合はR1とR2の両方で放電するためOFF遅延が約半分になります。"
        ),
    },
    "R1": {
        "title": "R1（充電用抵抗）",
        "spec": "100kΩ / 1/4W（0.25W）",
        "role": "IGが入ったときにC1へ流れ込む電流を制限し、ONまでの遅延時間を作ります。",
        "note": "R2との分圧（100kΩ : 100kΩ）により、C1の最終電圧をIG電圧の約半分（約6.9V）に抑えます。",
    },
    "D_fast": {
        "title": "D_fast（高速放電ダイオード：オプション）",
        "spec": "小信号ダイオード（1N4148など）",
        "role": "IGが切れた際、C1の電荷をR1をバイパスして瞬時に逃がし、OFF遅延をなくします。",
        "note": "カソード（帯側）をIG側、アノードをC1/REF側に接続します。有効時はIGラインがGNDへ落ちる前提の動作です。",
    },
    "C1": {
        "title": "C1（遅延用電解コンデンサ）",
        "spec": "220μF（可変100〜470μF） / 耐圧16V〜25V / 105℃品",
        "role": "電荷をゆっくり溜めてゆっくり放出することで、ON/OFFの遅延時間を生み出す心臓部です。",
        "note": "車内は高温になるため85℃品ではなく必ず105℃品を選定してください。極性あり（＋をREF側、−をGND側）。",
    },
    "R2": {
        "title": "R2（分圧・放電用抵抗）",
        "spec": "100kΩ / 1/4W（0.25W）",
        "role": "R1と組んでREFの最終電圧を決め、IG OFF時にはC1の電荷をGNDへゆっくり逃がします。",
        "note": "IG OFF時の放電時定数は τ = R2 × C1 となります（220μF時 約22秒）。",
    },
    "TL431": {
        "title": "TL431（シャントレギュレータ）",
        "spec": "基準電圧 2.5V / 最小動作電流 1mA（TO-92等）",
        "role": "REF端子が2.5Vを超えた瞬間にカソード〜アノード間を一気に導通させる精密スイッチとして使います。",
        "note": "ピン配列（REF / A / K）の誤配線に注意。ON時のカソード電圧は約2.0Vになります。",
    },
    "R3": {
        "title": "R3（ゲートプルアップ抵抗）",
        "spec": "10kΩ（安定重視なら4.7kΩ） / 1/4W",
        "role": "待機中（TL431 OFF時）にP-MOSFETのゲートを+Bと同電位に引き上げ、確実にOFFを保ちます。",
        "note": "TL431の安定動作には1mA以上が必要なため、+B=12V付近での確実性を上げるなら4.7kΩ（約2mA）も推奨です。",
    },
    "ZD": {
        "title": "ZD（ゲート保護ツェナーダイオード）",
        "spec": "12V / 0.5W〜1W",
        "role": "ソース−ゲート間の電圧が過大になり、P-MOSFETのゲート酸化膜が破壊されるのを防ぎます。",
        "note": (
            "カソード（帯側）を+B（ソース側）、アノードをゲート側に接続します。"
            "実機ではサージ対策としてゲートとTL431カソード間に1kΩ〜2.2kΩの保護抵抗を入れるとさらに安全です。"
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
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("車載IG連動 遅延ON/OFF回路シミュレーター（TL431 + P-MOSFET）")
        self.root.geometry("1140x750")
        self.root.minsize(1040, 700)

        # OSごとの見やすいフォント設定
        sys_name = platform.system()
        if sys_name == "Windows":
            self.font_family = "Yu Gothic UI"
        elif sys_name == "Darwin":
            self.font_family = "Hiragino Sans"
        else:
            self.font_family = "Sans"

        self.circuit = CircuitSimulation()
        self.c1_uf = tk.DoubleVar(value=self.circuit.c1_uf)
        self.fast_discharge = tk.BooleanVar(value=self.circuit.fast_discharge)
        self.speed_mult = tk.DoubleVar(value=5.0)
        self.selected_part = "TL431"

        self.window_sec = 60.0

        self.part_shapes = {}
        self.wire_items = {}

        self._build_ui()
        self._draw_schematic_base()
        self._select_part("TL431")
        self._update_schematic_visuals()
        self._draw_waveform()

        # シミュレーションループ開始（33ms間隔 ≒ 30FPS）
        self.dt_real = 0.033
        self.root.after(int(self.dt_real * 1000), self._tick)

    def _build_ui(self):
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
            status_box, text="REF (C1) 電圧: 0.00 V", font=(self.font_family, 10, "bold")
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

        self.lbl_out = tk.Label(
            status_box,
            text="DC-DC 出力: OFF (0.0V)",
            font=(self.font_family, 11, "bold"),
            bg="#30363d",
            fg="#c9d1d9",
            pady=4,
        )
        self.lbl_out.grid(row=2, column=0, columnspan=2, sticky="ew", padx=4, pady=(6, 2))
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
        ctrl_box = ttk.LabelFrame(bottom_frame, text="コントロール", padding=10, width=320)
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
            pady=8,
            cursor="hand2",
            command=self._toggle_ig,
        )
        self.btn_ig.pack(fill=tk.X, pady=(0, 12))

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

        self.lbl_tau_est = ttk.Label(
            ctrl_box,
            text="目安: ON約4.9秒 / OFF約22.3秒",
            font=(self.font_family, 8),
            foreground="#57606a",
        )
        self.lbl_tau_est.pack(anchor="w", pady=(0, 10))

        # 高速放電ダイオード
        self.chk_fast = ttk.Checkbutton(
            ctrl_box,
            text="高速放電ダイオード有効（OFF遅延なし）",
            variable=self.fast_discharge,
            command=self._on_fast_toggle,
        )
        self.chk_fast.pack(anchor="w", pady=(0, 10))

        # 再生速度
        speed_frame = ttk.Frame(ctrl_box)
        speed_frame.pack(fill=tk.X, pady=(0, 12))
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
            bottom_frame, text="REF (C1) 電圧推移 ＆ 出力ON区間（直近60秒）", padding=6
        )
        wave_box.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True)

        self.wave_canvas = tk.Canvas(
            wave_box, width=760, height=255, bg="#0d1117", highlightthickness=0
        )
        self.wave_canvas.pack(fill=tk.BOTH, expand=True)

    # ==========================================================
    # 回路図のベース描画
    # ==========================================================
    def _draw_schematic_base(self):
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
        # R1 -> NODE_REF -> C1 / R2 / TL431 REF
        self.wire_items["ref_node"] = [
            c.create_line(168, 108, 274, 108, width=2.5, fill="#484f58"),
            c.create_line(205, 108, 205, 168, width=2.5, fill="#484f58"),
            c.create_line(255, 108, 255, 168, width=2.5, fill="#484f58"),
            c.create_line(274, 108, 274, 228, 288, 228, width=2.5, fill="#484f58"),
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

        # ゲートライン（TL431カソード <-> R3 <-> ZD <-> MOSFETゲート）
        self.wire_items["gate"] = [
            c.create_line(316, 196, 316, 162, 545, 162, width=2.5, fill="#f85149"),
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
        # C1
        self._make_part_box("C1", 180, 168, 230, 240, "C1\n220μF", "#21262d")
        self.txt_c1_label = c.find_withtag("label_C1")[0]
        # R2
        self._make_part_box("R2", 236, 168, 274, 240, "R2\n100k", "#21262d")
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
        # P-MOSFET
        self._make_part_box("MOSFET", 545, 86, 622, 186, "P-MOS\nFET", "#21262d")
        c.create_text(580, 95, text="S", fill="#8b949e", font=(self.font_family, 8, "bold"))
        c.create_text(553, 162, text="G", fill="#8b949e", font=(self.font_family, 8, "bold"))
        c.create_text(580, 177, text="D", fill="#8b949e", font=(self.font_family, 8, "bold"))

        # 昇降圧DC-DC
        self._make_part_box("DCDC", 515, 232, 655, 294, "昇降圧 DC-DC\n(出力: OFF)", "#21262d")
        self.txt_dcdc_label = c.find_withtag("label_DCDC")[0]

        # REF電圧のリアルタイム吹き出し
        self.txt_vref_badge = c.create_text(
            205, 148, text="0.00V", fill="#58a6ff", font=(self.font_family, 9, "bold")
        )

    def _make_part_box(self, key: str, x1: int, y1: int, x2: int, y2: int, text: str, fill: str):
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
        c_uf = round(self.c1_uf.get())
        self.circuit.c1_uf = self.c1_uf.get()
        self.lbl_c1_val.config(text=f"{c_uf} μF")
        self.sch_canvas.itemconfig(self.txt_c1_label, text=f"C1\n{c_uf}μF")
        self._update_tau_label()

    def _on_fast_toggle(self):
        self.circuit.fast_discharge = self.fast_discharge.get()
        self._update_tau_label()
        self._update_schematic_visuals()

    def _update_tau_label(self):
        self.circuit.c1_uf = self.c1_uf.get()
        t_on, t_off = self.circuit.estimate_delays()
        if self.circuit.fast_discharge:
            t_off_str = "約0.5秒（即OFF）"
        else:
            t_off_str = f"約{t_off:.1f}秒"

        self.lbl_tau_est.config(text=f"目安: ON約{t_on:.1f}秒 / OFF{t_off_str}")

    def _reset_sim(self):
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
        self.lbl_time.config(text=f"経過時間: {self.circuit.sim_time:.1f} 秒")
        self.lbl_vref.config(text=f"REF (C1) 電圧: {self.circuit.v_ref:.2f} V")
        self.lbl_vgate.config(text=f"ゲート電圧: {self.circuit.v_gate:.2f} V")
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

        # REFノード色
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
                outline = "#58a6ff" if (key != "D_fast" or d_fast_active) else "#30363d"
                width = 1.5

            c.itemconfig(rect, fill=fill, outline=outline, width=width)
            c.itemconfig(label, fill=text_color)

        # テキスト更新
        c.itemconfig(
            self.txt_vref_badge,
            text=f"{self.circuit.v_ref:.2f}V",
            fill="#3fb950" if self.circuit.tl431_on else "#58a6ff",
        )
        c.itemconfig(
            self.txt_dcdc_label,
            text=f"昇降圧 DC-DC\n(出力: {'ON ' + str(self.circuit.v_bat) + 'V' if self.circuit.mosfet_on else 'OFF'})",
        )

    # ==========================================================
    # 波形グラフ描画
    # ==========================================================
    def _draw_waveform(self):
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
            return pad_l + ((t - t_start) / self.window_sec) * plot_w

        def ty(v: float) -> float:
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
            on_start = None
            for t, _, is_on in pts:
                if is_on and on_start is None:
                    on_start = t
                elif not is_on and on_start is not None:
                    c.create_rectangle(
                        tx(on_start), pad_t, tx(t), h - pad_b,
                        fill="#122d1e", outline=""
                    )
                    on_start = None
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
            coords = []
            for t, v, _ in pts:
                coords.extend([tx(t), ty(v)])
            c.create_line(*coords, fill="#58a6ff", width=2.5, smooth=False)

            # 現在点マーカー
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
            text="■ 青線: REF(C1)電圧   ■ 緑背景: MOSFET ON（DC-DC通電）",
            anchor="w",
            fill="#c9d1d9",
            font=(self.font_family, 8),
        )


def main():
    root = tk.Tk()
    DelayCircuitSimulator(root)
    root.mainloop()


if __name__ == "__main__":
    main()
