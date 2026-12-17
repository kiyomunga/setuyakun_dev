import streamlit as st
import pandas as pd
import datetime
import time
from streamlit_gsheets import GSheetsConnection
import plotly.express as px
import plotly.graph_objects as go
from gspread.exceptions import APIError

# --- 1. UI・システム設定 ---
st.set_page_config(
    page_title="せつやくん - 予測型資産管理 完全版",
    page_icon="https://raw.githubusercontent.com/kiyomunga/setuyakun_dev/main/icon.png",
    layout="wide"
)

conn = st.connection("gsheets", type=GSheetsConnection)

# APIリトライ付き読み書きラッパー（429/5xx耐性＋エラー詳細可視化）
def execute_with_retry(func, max_retries=4):
    for attempt in range(max_retries):
        try:
            return func()
        except APIError as e:
            err_msg = str(e)
            if ("429" in err_msg or "500" in err_msg or "503" in err_msg) and attempt < max_retries - 1:
                time.sleep(3 * (2 ** attempt))  # 3秒, 6秒, 12秒と待機
                continue
            st.error(f"Google Sheets APIエラー詳細: {err_msg}")
            raise e

SHEET_SCHEMAS = {
    "sources": ['財源名', '初期残高'],
    "transactions": ['日付', '出金元', '入金先', '金額', 'メモ', 'カテゴリ', 'イベントID'],
    "events": ['イベントID', 'イベント名', '総予算', '実績額', 'is_included', 'is_completed', '作成日', '対象年', '予定月'],
    "event_details": ['イベントID', '項目名', '予算額'],
    "config": ['対象年', '前年末貯蓄', '予測収入', '目標貯蓄'],
    "fixed_costs": ['対象年', '項目名', '予算額'],
    "income_details": ['対象年', '項目名', '金額'],
}

def get_gspread_worksheet(sheet_name):
    try:
        client = getattr(conn, "_instance", None) or getattr(conn, "client", None)
        if client is not None and hasattr(client, "_open_spreadsheet"):
            ss = client._open_spreadsheet()
            return ss.worksheet(sheet_name)
        if client is not None and hasattr(client, "client") and hasattr(client, "spreadsheet"):
            return client.spreadsheet.worksheet(sheet_name)
    except Exception:
        return None
    return None

def sort_events_chronologically(df):
    if df is None or df.empty:
        return df
    df_s = df.copy()
    # 1〜12月を昇順、0（未定）や不正値は末尾（99）に配置
    df_s['_sort_month'] = df_s['予定月'].apply(lambda m: int(m) if 1 <= int(m) <= 12 else 99)
    df_s = df_s.sort_values(by=['対象年', '_sort_month', 'イベントID'], ascending=[True, True, True])
    return df_s.drop(columns=['_sort_month']).reset_index(drop=True)

def normalize_sheet(sheet_name, df):
    expected_cols = SHEET_SCHEMAS[sheet_name]
    if df is None or df.empty:
        return pd.DataFrame(columns=expected_cols)

    df = df.dropna(how="all").copy()
    for col in expected_cols:
        if col not in df.columns:
            df[col] = 0 if col == '予定月' else ""
    df = df[expected_cols].copy()

    if sheet_name == "sources":
        df['財源名'] = df['財源名'].fillna('').astype(str)
        df['初期残高'] = pd.to_numeric(df['初期残高'], errors='coerce').fillna(0).astype(int)
    elif sheet_name == "transactions":
        df['日付'] = df['日付'].fillna('').astype(str)
        df['出金元'] = df['出金元'].fillna('').astype(str)
        df['入金先'] = df['入金先'].fillna('').astype(str)
        df['金額'] = pd.to_numeric(df['金額'], errors='coerce').fillna(0).astype(int)
        df['メモ'] = df['メモ'].fillna('').astype(str)
        df['カテゴリ'] = df['カテゴリ'].fillna('').astype(str)
        df['イベントID'] = df['イベントID'].fillna('').astype(str)
    elif sheet_name == "events":
        df['イベントID'] = df['イベントID'].fillna('').astype(str)
        df['イベント名'] = df['イベント名'].fillna('').astype(str)
        df['総予算'] = pd.to_numeric(df['総予算'], errors='coerce').fillna(0).astype(int)
        df['実績額'] = pd.to_numeric(df['実績額'], errors='coerce').fillna(0).astype(int)
        df['is_included'] = df['is_included'].replace({'TRUE': True, 'FALSE': False, 'True': True, 'False': False, '': False}).fillna(False).astype(bool)
        df['is_completed'] = df['is_completed'].replace({'TRUE': True, 'FALSE': False, 'True': True, 'False': False, '': False}).fillna(False).astype(bool)
        df['作成日'] = df['作成日'].fillna('').astype(str)
        df['対象年'] = pd.to_numeric(df['対象年'], errors='coerce').fillna(datetime.datetime.now().year).astype(int)
        df['予定月'] = pd.to_numeric(df['予定月'], errors='coerce').fillna(0).astype(int)
        df = sort_events_chronologically(df)
    elif sheet_name == "event_details":
        df['イベントID'] = df['イベントID'].fillna('').astype(str)
        df['項目名'] = df['項目名'].fillna('').astype(str)
        df['予算額'] = pd.to_numeric(df['予算額'], errors='coerce').fillna(0).astype(int)
    elif sheet_name == "config":
        df['対象年'] = pd.to_numeric(df['対象年'], errors='coerce').fillna(datetime.datetime.now().year).astype(int)
        df['前年末貯蓄'] = pd.to_numeric(df['前年末貯蓄'], errors='coerce').fillna(0).astype(int)
        df['予測収入'] = pd.to_numeric(df['予測収入'], errors='coerce').fillna(0).astype(int)
        df['目標貯蓄'] = pd.to_numeric(df['目標貯蓄'], errors='coerce').fillna(0).astype(int)
    elif sheet_name == "fixed_costs":
        df['対象年'] = pd.to_numeric(df['対象年'], errors='coerce').fillna(datetime.datetime.now().year).astype(int)
        df['項目名'] = df['項目名'].fillna('').astype(str)
        df['予算額'] = pd.to_numeric(df['予算額'], errors='coerce').fillna(0).astype(int)
    elif sheet_name == "income_details":
        df['対象年'] = pd.to_numeric(df['対象年'], errors='coerce').fillna(datetime.datetime.now().year).astype(int)
        df['項目名'] = df['項目名'].fillna('').astype(str)
        df['金額'] = pd.to_numeric(df['金額'], errors='coerce').fillna(0).astype(int)

    return df.reset_index(drop=True)

def load_all_data(force=False):
    if force or "db_loaded" not in st.session_state:
        st.cache_data.clear()
        for sheet, cols in SHEET_SCHEMAS.items():
            df = execute_with_retry(
                lambda s=sheet: conn.read(worksheet=s, ttl=0)
            )
            norm_df = normalize_sheet(sheet, df)
            st.session_state[f"df_{sheet}"] = norm_df
            st.session_state[f"rowcount_{sheet}"] = len(norm_df)
        st.session_state["db_loaded"] = True

def save_sheet(sheet_name, df, check_lock=True):
    df_clean = normalize_sheet(sheet_name, df)
    if check_lock:
        ws = get_gspread_worksheet(sheet_name)
        if ws is not None:
            remote_vals = execute_with_retry(lambda: ws.col_values(1))
            remote_rows = max(len([v for v in remote_vals if str(v).strip() != ""]) - 1, 0)
            local_rows = st.session_state.get(f"rowcount_{sheet_name}", remote_rows)
            if remote_rows != local_rows:
                st.warning(f"⚠️ 別の端末で `{sheet_name}` が更新されていたため、データ消失を防ぐため保存を中止しました。サイドバーの「🔄 スプレッドシートから最新取得」を押してやり直してください。")
                return False

    execute_with_retry(lambda: conn.update(worksheet=sheet_name, data=df_clean))
    st.session_state[f"df_{sheet_name}"] = df_clean.copy()
    st.session_state[f"rowcount_{sheet_name}"] = len(df_clean)
    return True

def append_transaction_row(new_row_dict):
    row_values = [
        new_row_dict['日付'],
        new_row_dict['出金元'],
        new_row_dict['入金先'],
        int(new_row_dict['金額']),
        new_row_dict['メモ'],
        new_row_dict['カテゴリ'],
        new_row_dict['イベントID'],
    ]
    ws = get_gspread_worksheet("transactions")
    if ws is not None:
        execute_with_retry(lambda: ws.append_row(row_values, value_input_option="USER_ENTERED"))
        df_local = st.session_state["df_transactions"].copy()
        df_local = pd.concat([df_local, pd.DataFrame([new_row_dict])], ignore_index=True)
        df_local = normalize_sheet("transactions", df_local)
        st.session_state["df_transactions"] = df_local
        st.session_state["rowcount_transactions"] = len(df_local)
        return True
    df_tx_raw = get_transactions()
    df_tx_updated = pd.concat([df_tx_raw, pd.DataFrame([new_row_dict])], ignore_index=True)
    return save_sheet("transactions", df_tx_updated, check_lock=False)

def get_sources(): return st.session_state["df_sources"].copy()
def update_sources(df): return save_sheet("sources", df)

def get_transactions(): return st.session_state["df_transactions"].copy()
def update_transactions(df): return save_sheet("transactions", df)

def get_events(): return st.session_state["df_events"].copy()
def update_events(df): return save_sheet("events", df)

def get_event_details(): return st.session_state["df_event_details"].copy()
def update_event_details(df): return save_sheet("event_details", df)

def get_config(): return st.session_state["df_config"].copy()
def update_config(df): return save_sheet("config", df)

def get_fixed_costs(): return st.session_state["df_fixed_costs"].copy()
def update_fixed_costs(df): return save_sheet("fixed_costs", df)

def get_income_details(): return st.session_state["df_income_details"].copy()
def update_income_details(df): return save_sheet("income_details", df)

# --- 2. 数式パーサー ---
def parse_math(expr):
    if not expr: return 0
    try:
        expr_clean = str(expr).replace('×', '*').replace('÷', '/').replace('＋', '+').replace('－', '-')
        return int(eval(expr_clean, {"__builtins__": {}}))
    except:
        return None

# --- 3. 演算エンジン ---
def calculate_system_state(target_year):
    state = {}
    
    df_src = get_sources()
    df_tx = get_transactions()
    if not df_tx.empty:
        df_tx['年'] = pd.to_datetime(df_tx['日付'], errors='coerce').dt.year
    else:
        df_tx['年'] = pd.Series(dtype='float64')
    
    balances = {str(row['財源名']): int(row['初期残高']) for _, row in df_src.iterrows()} if not df_src.empty else {}
    if not df_tx.empty:
        for _, row in df_tx.iterrows():
            src, dest, amt = str(row['出金元']), str(row['入金先']), int(row['金額'])
            if src in balances: balances[src] -= amt
            if dest in balances: balances[dest] += amt
    state['total_assets'] = sum(balances.values()) if balances else 0
    state['balances'] = balances
    
    df_conf = get_config()
    base_saving = target_saving = 0
    if not df_conf.empty:
        conf_target = df_conf[df_conf['対象年'] == target_year]
        if not conf_target.empty:
            base_saving = int(conf_target.iloc[0]['前年末貯蓄'])
            target_saving = int(conf_target.iloc[0]['目標貯蓄'])
    
    df_inc_det = get_income_details()
    total_income = 0
    df_inc_det_y = pd.DataFrame(columns=SHEET_SCHEMAS["income_details"])
    if not df_inc_det.empty:
        df_inc_det_y = df_inc_det[df_inc_det['対象年'] == target_year].copy()
        total_income = int(df_inc_det_y['金額'].sum())
        
    df_fc = get_fixed_costs()
    fc_total = int(df_fc[df_fc['対象年'] == target_year]['予算額'].sum()) if not df_fc.empty else 0

    df_ev = get_events()
    df_ev_details = get_event_details()
    if not df_ev.empty:
        if not df_ev_details.empty:
            budget_map = df_ev_details.groupby('イベントID')['予算額'].sum().to_dict()
            df_ev['総予算'] = df_ev['イベントID'].map(budget_map).fillna(0).astype(int)
        df_ev = sort_events_chronologically(df_ev)
            
    df_ev_y = df_ev[df_ev['対象年'] == target_year].copy() if not df_ev.empty else pd.DataFrame()
    ev_total = int(df_ev_y['総予算'].sum()) if not df_ev_y.empty else 0

    df_exp_year = df_tx[(df_tx['入金先'] == '外部') & (df_tx['年'] == target_year)]
    df_inc_year = df_tx[(df_tx['出金元'] == '外部') & (df_tx['年'] == target_year)]
    event_actuals = df_exp_year.groupby('イベントID')['金額'].sum().to_dict() if not df_exp_year.empty else {}
    
    completed_delta = 0
    if not df_ev_y.empty:
        df_ev_y['実績額'] = df_ev_y['イベントID'].map(event_actuals).fillna(0).astype(int)
        completed_events = df_ev_y[df_ev_y['is_completed'] == True]
        for _, ev in completed_events.iterrows():
            completed_delta += (ev['総予算'] - ev['実績額'])
            
    extra_income = int(df_inc_year[df_inc_year['カテゴリ'] == '臨時収入']['金額'].sum()) if not df_inc_year.empty else 0
    planned_income_actual = int(df_inc_year[df_inc_year['カテゴリ'] != '臨時収入']['金額'].sum()) if not df_inc_year.empty else 0
    
    state['planned_income_budget'] = total_income
    state['planned_income_actual'] = planned_income_actual
    state['extra_income'] = extra_income

    inc_actual_by_cat = df_inc_year[df_inc_year['カテゴリ'] != '臨時収入'].groupby('カテゴリ')['金額'].sum().to_dict() if not df_inc_year.empty else {}
    planned_items = df_inc_det_y.groupby('項目名')['金額'].sum().to_dict() if not df_inc_det_y.empty else {}
    all_inc_keys = list(dict.fromkeys(list(planned_items.keys()) + list(inc_actual_by_cat.keys())))
    
    inc_progress_rows = []
    for k in all_inc_keys:
        b_amt = int(planned_items.get(k, 0))
        a_amt = int(inc_actual_by_cat.get(k, 0))
        rate = (a_amt / b_amt * 100) if b_amt > 0 else (100.0 if a_amt > 0 else 0.0)
        inc_progress_rows.append({
            '収入源（要因）': k,
            '予測収入': b_amt,
            '実績収入': a_amt,
            '達成率': rate,
            '残り見込み': b_amt - a_amt
        })
    state['income_progress_df'] = pd.DataFrame(inc_progress_rows)

    budget_surplus = (base_saving + total_income) - target_saving - fc_total - ev_total
    current_surplus = budget_surplus + completed_delta + extra_income
    state['surplus_pool'] = current_surplus
    
    now = datetime.datetime.now()
    if target_year == now.year:
        df_exp_base_ytd = df_exp_year[df_exp_year['イベントID'] == '']
        spent_ytd = int(df_exp_base_ytd['金額'].sum()) if not df_exp_base_ytd.empty else 0
        
        current_month_str = now.strftime('%Y-%m')
        spent_this_month = int(df_exp_base_ytd[df_exp_base_ytd['日付'].str.startswith(current_month_str)]['金額'].sum()) if not df_exp_base_ytd.empty else 0
        spent_before_this_month = spent_ytd - spent_this_month
        
        budget_at_start_of_month = current_surplus - spent_before_this_month
        remaining_months = 12 - now.month + 1
        
        monthly_limit = budget_at_start_of_month / remaining_months if remaining_months > 0 else 0
        this_month_remaining = monthly_limit - spent_this_month
        
        state['monthly_limit'] = monthly_limit
        state['this_month_spent'] = spent_this_month
        state['this_month_remaining'] = this_month_remaining
    else:
        state['monthly_limit'] = current_surplus / 12
        state['this_month_spent'] = 0
        state['this_month_remaining'] = 0
        
    return state, df_tx, df_ev, df_conf, df_ev_details, df_fc, df_inc_det, df_src

def build_balance_history(df_src, df_tx):
    if df_src.empty or df_tx.empty:
        return pd.DataFrame()
    df_valid = df_tx.copy()
    df_valid['dt'] = pd.to_datetime(df_valid['日付'], errors='coerce')
    df_valid = df_valid.dropna(subset=['dt']).sort_values('dt')
    if df_valid.empty:
        return pd.DataFrame()

    running = {str(row['財源名']): int(row['初期残高']) for _, row in df_src.iterrows()}
    records = []

    start_dt = df_valid['dt'].min() - pd.Timedelta(days=1)
    init_row = {'日付': start_dt}
    init_row.update(running)
    init_row['合計'] = sum(running.values())
    records.append(init_row)

    for dt_val, grp in df_valid.groupby('dt'):
        for _, row in grp.iterrows():
            src, dest, amt = str(row['出金元']), str(row['入金先']), int(row['金額'])
            if src in running:
                running[src] -= amt
            if dest in running:
                running[dest] += amt
        rec = {'日付': dt_val}
        rec.update(running)
        rec['合計'] = sum(running.values())
        records.append(rec)

    return pd.DataFrame(records)

# --- 4. フロントエンド・レンダリング ---
st.title('資産管理システム Ver.8.6 (年次移行アシスト対応版)')

current_year_default = datetime.datetime.now().year
target_year_ui = st.sidebar.number_input("📅 基準年（全体対象）", min_value=2020, max_value=2050, value=current_year_default, step=1)

if st.sidebar.button("🔄 スプレッドシートから最新取得"):
    load_all_data(force=True)
    st.rerun()
else:
    load_all_data(force=False)

state, df_tx, df_ev, df_conf, df_ev_details, df_fc, df_inc_det, df_src = calculate_system_state(target_year_ui)

tab1, tab2, tab3, tab4, tab5, tab6 = st.tabs(['📊 ダッシュボード', '📝 記録＆履歴', '✍️ 予算案入力', '👁️ 予算案確認', '🎪 イベント制御', '🔄 年次移行'])

# ==========================================
# タブ1：ダッシュボード
# ==========================================
with tab1:
    st.header(f"🎯 KGIマイルストーン & 実績監視 ({target_year_ui}年)")
    
    st.subheader("💰 現在のハードウェア（資産）状況")
    col1, col2, col3 = st.columns(3)
    col1.metric("総資産額（合算）", f"¥{state['total_assets']:,}")
    col2.metric("余剰プール（予算+差分還元）", f"¥{int(state['surplus_pool']):,}", f"臨時収入加算済: +¥{state['extra_income']:,}")
    
    if target_year_ui == current_year_default:
        remaining = int(state['this_month_remaining'])
        delta_color = "normal" if remaining >= 0 else "inverse"
        col3.metric(f"{datetime.datetime.now().month}月の自由利用残枠", f"¥{remaining:,}", f"今月消費: ¥{int(state['this_month_spent']):,}", delta_color=delta_color)
    else:
        col3.metric("月平均利用可能枠", f"¥{int(state['monthly_limit']):,}")

    balances = state['balances']
    if balances:
        st.write("＜各財源の残高＞")
        cols = st.columns(len(balances))
        for idx, (source_name, balance) in enumerate(balances.items()):
            cols[idx].metric(label=source_name, value=f"¥{balance:,}")
    else:
        st.info("登録されている財源がありません。")

    st.write("---")
    st.subheader(f"⏱️ 日常支出ペース監視 ({target_year_ui}年：理想ライン vs 実績)")
    surplus_val = float(state['surplus_pool'])
    df_daily_exp = df_tx[(df_tx['入金先'] == '外部') & (df_tx['年'] == target_year_ui) & (df_tx['イベントID'] == '')].copy()
    months_all = list(range(1, 13))
    month_labels = [f"{m}月" for m in months_all]
    ideal_cum = [surplus_val * (m / 12.0) for m in months_all]

    if not df_daily_exp.empty:
        df_daily_exp['月'] = pd.to_datetime(df_daily_exp['日付'], errors='coerce').dt.month
        monthly_spent_map = df_daily_exp.groupby('月')['金額'].sum().to_dict()
    else:
        monthly_spent_map = {}

    now_dt = datetime.datetime.now()
    last_actual_month = now_dt.month if target_year_ui == now_dt.year else 12
    actual_cum = []
    running_exp = 0
    for m in months_all:
        if m <= last_actual_month:
            running_exp += int(monthly_spent_map.get(m, 0))
            actual_cum.append(running_exp)
        else:
            actual_cum.append(None)

    fig_pace = go.Figure()
    fig_pace.add_trace(go.Scatter(
        x=month_labels, y=ideal_cum,
        mode='lines+markers', name='理想ペース（均等消化）',
        line=dict(color='#A0AEC0', dash='dash')
    ))
    fig_pace.add_trace(go.Scatter(
        x=month_labels, y=actual_cum,
        mode='lines+markers', name='累積日常支出（実績）',
        line=dict(color='#FF4B4B', width=3)
    ))
    fig_pace.update_layout(
        yaxis_title='累積金額（円）',
        hovermode='x unified',
        legend=dict(orientation='h', yanchor='bottom', y=1.02, xanchor='right', x=1)
    )
    st.plotly_chart(fig_pace, use_container_width=True)

    st.write("---")
    st.subheader("🏦 財源別の残高推移（キャッシュフロー）")
    df_bal_hist = build_balance_history(df_src, df_tx)
    if not df_bal_hist.empty:
        bal_cols = [c for c in df_bal_hist.columns if c != '日付']
        default_sel = ['合計'] + [c for c in bal_cols if c != '合計']
        selected_bals = st.multiselect("表示する財源", options=bal_cols, default=default_sel)
        if selected_bals:
            fig_bal = px.line(
                df_bal_hist, x='日付', y=selected_bals,
                markers=False,
                labels={'value': '残高（円）', 'variable': '財源'},
            )
            fig_bal.update_layout(
                hovermode='x unified',
                legend=dict(orientation='h', yanchor='bottom', y=1.02, xanchor='right', x=1)
            )
            st.plotly_chart(fig_bal, use_container_width=True)
        else:
            st.info("表示する財源を1つ以上選択してください。")
    else:
        st.info("残高推移を描画できる取引データがありません。")

    st.write("---")
    st.subheader(f"📈 収入予実進捗 ({target_year_ui}年)")
    inc_budget = state['planned_income_budget']
    inc_actual = state['planned_income_actual']
    inc_rate = (inc_actual / inc_budget * 100) if inc_budget > 0 else 0.0
    inc_diff = inc_budget - inc_actual

    ic1, ic2, ic3, ic4 = st.columns(4)
    ic1.metric("当年予測収入（計画）", f"¥{inc_budget:,}")
    ic2.metric("計画内 収入実績", f"¥{inc_actual:,}", f"達成率: {inc_rate:.1f}%")
    ic3.metric("予測に対する残り見込み", f"¥{inc_diff:,}")
    ic4.metric("臨時収入（余剰直行枠）", f"¥{state['extra_income']:,}")

    if inc_budget > 0:
        st.progress(min(max(inc_actual / inc_budget, 0.0), 1.0))

    df_inc_prog = state['income_progress_df']
    if not df_inc_prog.empty:
        df_inc_disp = df_inc_prog.copy()
        df_inc_disp['予測収入'] = df_inc_disp['予測収入'].apply(lambda x: f"¥{x:,}")
        df_inc_disp['実績収入'] = df_inc_disp['実績収入'].apply(lambda x: f"¥{x:,}")
        df_inc_disp['達成率'] = df_inc_disp['達成率'].apply(lambda x: f"{x:.1f}%")
        df_inc_disp['残り見込み'] = df_inc_disp['残り見込み'].apply(lambda x: f"¥{x:,}")
        st.dataframe(df_inc_disp, use_container_width=True, hide_index=True)
    else:
        st.info("予測収入内訳または収入実績のデータがまだありません。")

    st.write("---")
    st.subheader(f'月別・目的別 支出分析 ({target_year_ui}年)')
    if not df_tx.empty:
        df_exp = df_tx[(df_tx['入金先'] == '外部') & (df_tx['年'] == target_year_ui)].copy()
        if not df_exp.empty:
            df_exp['年月'] = pd.to_datetime(df_exp['日付'], errors='coerce').dt.strftime('%Y-%m')
            months = sorted(df_exp['年月'].dropna().unique(), reverse=True)
            if months:
                selected_month = st.selectbox('分析対象月', months)
                df_month = df_exp[df_exp['年月'] == selected_month]
                if not df_month.empty:
                    df_grouped = df_month.groupby('カテゴリ')['金額'].sum().reset_index()
                    fig = px.pie(df_grouped, values='金額', names='カテゴリ', hole=0.4, title=f'{selected_month} リソース配分比率', color_discrete_sequence=px.colors.qualitative.Pastel)
                    st.plotly_chart(fig, use_container_width=True)
                    
                    month_total = int(df_month['金額'].sum())
                    st.markdown(f"**{selected_month} 総出費: ¥{month_total:,}**")
                    
                    df_table = df_grouped.sort_values(by='金額', ascending=False).copy()
                    df_table['金額'] = df_table['金額'].apply(lambda x: f"¥{int(x):,}")
                    st.dataframe(df_table, use_container_width=True, hide_index=True)
            else:
                st.info('有効な日付の支出データがありません。')
        else:
            st.info('支出データがありません。')

# ==========================================
# タブ2：トランザクション記録＆履歴
# ==========================================
with tab2:
    st.header('📝 お金の出入りを記録')
    source_options = ['外部'] + list(state['balances'].keys()) if state['balances'] else ['外部']
    expense_categories = ['食費', '学業', '移動費', 'スポーツ', '趣味・娯楽', '日用品', '交際費', '資金移動', 'その他']
    
    planned_inc_names = []
    if not df_inc_det.empty:
        planned_inc_names = df_inc_det[df_inc_det['対象年'] == target_year_ui]['項目名'].dropna().unique().tolist()
    income_categories = list(dict.fromkeys(planned_inc_names + ['臨時収入', 'その他収入']))
    
    event_options = [''] + df_ev[df_ev['対象年'] == target_year_ui]['イベントID'].tolist() if not df_ev.empty else ['']
    
    col_s1, col_s2 = st.columns(2)
    with col_s1:
        tx_src = st.selectbox('出金先', source_options, index=0, key='tx_src_sel')
    with col_s2:
        tx_dest = st.selectbox('入金先', source_options, index=0 if len(source_options) == 1 else 1, key='tx_dest_sel')
        
    is_income_tx = (tx_src == '外部' and tx_dest != '外部')
    is_expense_tx = (tx_dest == '外部' and tx_src != '外部')
    
    with st.form(key='tx_form', clear_on_submit=True):
        col1, col2 = st.columns(2)
        with col1:
            tx_date = st.date_input('日付', datetime.date.today())
            tx_amt = st.text_input('金額（数式可 例: 3000*5）', value="0")
        with col2:
            if is_income_tx:
                tx_cat = st.selectbox('収入要因（予測収入項目 / 臨時収入）', income_categories)
                tx_event = ''
            elif is_expense_tx:
                tx_cat = st.selectbox('支出カテゴリ', expense_categories)
                tx_event = st.selectbox(f'紐付けイベント ({target_year_ui}年)', event_options)
            else:
                tx_cat = st.selectbox('カテゴリ', ['資金移動'])
                tx_event = ''
            tx_memo = st.text_input('メモ（詳細・勤務月など）')
            
        if st.form_submit_button('トランザクションを実行'):
            parsed_amt = parse_math(tx_amt)
            if parsed_amt is None or parsed_amt <= 0: st.error('金額の入力または数式が不正です。')
            elif tx_src == '外部' and tx_dest == '外部': st.error('無効な取引です。')
            elif tx_src == tx_dest: st.error('同じ財源が選択されています。')
            else:
                new_row = {
                    '日付': tx_date.strftime('%Y-%m-%d'),
                    '出金元': tx_src,
                    '入金先': tx_dest,
                    '金額': parsed_amt,
                    'メモ': tx_memo,
                    'カテゴリ': tx_cat,
                    'イベントID': tx_event,
                }
                if append_transaction_row(new_row):
                    st.rerun()

    st.write('---')
    st.subheader('📜 取引履歴一覧（直近50件）')
    if not df_tx.empty:
        df_display = df_tx.drop(columns=['年'], errors='ignore').copy()
        df_display.insert(0, '行ID', df_display.index)
        
        def format_impact(row):
            amt = int(row['金額'])
            if row['出金元'] == '外部' and row['入金先'] != '外部': return f"+ ¥{amt:,}"
            elif row['入金先'] == '外部' and row['出金元'] != '外部': return f"- ¥{amt:,}"
            else: return f"± ¥{amt:,}"
                
        df_display['金額'] = df_display.apply(format_impact, axis=1)
        
        def color_impact(val):
            if isinstance(val, str):
                if val.startswith('+'): return 'color: #00BFFF; font-weight: bold;'
                elif val.startswith('-'): return 'color: #FF4B4B; font-weight: bold;'
            return ''
            
        df_reversed = df_display.iloc[::-1].head(50)
        try: df_styled = df_reversed.style.map(color_impact, subset=['金額'])
        except AttributeError: df_styled = df_reversed.style.applymap(color_impact, subset=['金額'])
        st.dataframe(df_styled, use_container_width=True, hide_index=True)

        with st.expander("🛠️ 誤入力の修正・削除（行IDを指定）"):
            tx_ids = df_reversed['行ID'].tolist()
            selected_id = st.selectbox("対象の行ID", tx_ids)
            target_row = df_tx.loc[selected_id]

            try:
                default_date = pd.to_datetime(target_row['日付']).date()
            except:
                default_date = datetime.date.today()

            all_cats = list(dict.fromkeys(expense_categories + income_categories + [str(target_row['カテゴリ'])]))
            with st.form(key='edit_tx_form'):
                ec1, ec2 = st.columns(2)
                with ec1:
                    e_date = st.date_input("日付", default_date)
                    e_src = st.selectbox("出金元", source_options, index=source_options.index(target_row['出金元']) if target_row['出金元'] in source_options else 0)
                    e_dest = st.selectbox("入金先", source_options, index=source_options.index(target_row['入金先']) if target_row['入金先'] in source_options else 0)
                    e_amt = st.text_input("金額（数式可）", value=str(int(target_row['金額'])))
                with ec2:
                    e_cat = st.selectbox("カテゴリ / 要因", all_cats, index=all_cats.index(target_row['カテゴリ']) if target_row['カテゴリ'] in all_cats else 0)
                    e_event_opts = list(dict.fromkeys(event_options + [str(target_row['イベントID'])]))
                    e_event = st.selectbox("紐付けイベント", e_event_opts, index=e_event_opts.index(str(target_row['イベントID'])))
                    e_memo = st.text_input("メモ", value=str(target_row['メモ']))

                bc1, bc2 = st.columns(2)
                save_clicked = bc1.form_submit_button("💾 修正を保存")
                delete_clicked = bc2.form_submit_button("🗑️ この行を削除")

                if save_clicked:
                    parsed_e_amt = parse_math(e_amt)
                    if parsed_e_amt is None or parsed_e_amt <= 0:
                        st.error("金額または数式が不正です。")
                    elif e_src == e_dest:
                        st.error("同じ財源が選択されています。")
                    else:
                        df_tx_raw = get_transactions()
                        df_tx_raw.loc[selected_id] = [e_date.strftime('%Y-%m-%d'), e_src, e_dest, parsed_e_amt, e_memo, e_cat, e_event]
                        if update_transactions(df_tx_raw):
                            st.success(f"行ID {selected_id} を修正しました。")
                            st.rerun()

                if delete_clicked:
                    df_tx_raw = get_transactions()
                    df_tx_raw = df_tx_raw.drop(index=selected_id).reset_index(drop=True)
                    if update_transactions(df_tx_raw):
                        st.success(f"行ID {selected_id} を削除しました。")
                        st.rerun()

# ==========================================
# タブ3：予算案入力 
# ==========================================
with tab3:
    st.header("✍️ 予算案入力タブ")
    st.subheader("⚙️ 全体予算ベース設定")
    with st.form(key='config_form'):
        col_y, col_b, col_t = st.columns(3)
        with col_y: input_year = st.number_input("対象年", value=target_year_ui, step=1)
        with col_b: in_base = st.text_input("前年末貯蓄（数式可）", value="0")
        with col_t: in_target = st.text_input("当年末目標貯蓄（数式可）", value="0")
        if st.form_submit_button("ベース設定を保存"):
            p_base, p_target = parse_math(in_base), parse_math(in_target)
            if p_base is not None and p_target is not None:
                df_conf = df_conf[df_conf['対象年'] != input_year] 
                df_conf = pd.concat([df_conf, pd.DataFrame([{'対象年': input_year, '前年末貯蓄': p_base, '予測収入': 0, '目標貯蓄': p_target}])], ignore_index=True)
                if update_config(df_conf):
                    st.rerun()
            else: st.error("入力された数式が不正です。")

    st.write("---")
    st.subheader("💰 当年予測収入内訳")
    with st.form(key='inc_form', clear_on_submit=True):
        inc_y, inc_n, inc_a = st.columns(3)
        with inc_y: inc_year = st.number_input("対象年", value=target_year_ui, step=1, key='incy')
        with inc_n: inc_name = st.text_input("項目名（例：東進バイト）")
        with inc_a: inc_amt_str = st.text_input("金額（数式可 例: 80000*12）", value="0")
        if st.form_submit_button("収入内訳を登録"):
            p_inc = parse_math(inc_amt_str)
            if inc_name and p_inc is not None:
                df_inc_det = pd.concat([df_inc_det, pd.DataFrame([{'対象年': inc_year, '項目名': inc_name, '金額': p_inc}])], ignore_index=True)
                if update_income_details(df_inc_det):
                    st.rerun()

    st.write("---")
    st.subheader("固定費用")
    with st.form(key='fc_form', clear_on_submit=True):
        fc_y, fc_n, fc_a = st.columns(3)
        with fc_y: fc_year = st.number_input("対象年", value=target_year_ui, step=1, key='fcy')
        with fc_n: fc_name = st.text_input("項目名（例：Gemini）")
        with fc_a: fc_amt_str = st.text_input("予算額（数式可 例: 1500*12）", value="0")
        if st.form_submit_button("固定費用を登録"):
            p_fc = parse_math(fc_amt_str)
            if fc_name and p_fc is not None:
                df_fc = pd.concat([df_fc, pd.DataFrame([{'対象年': fc_year, '項目名': fc_name, '予算額': p_fc}])], ignore_index=True)
                if update_fixed_costs(df_fc):
                    st.rerun()

    st.write("---")
    st.subheader("イベント登録")
    with st.form(key='ev_reg_form', clear_on_submit=True):
        ev_y, ev_m, ev_i, ev_n = st.columns(4)
        with ev_y: ev_year = st.number_input("対象年", value=target_year_ui, step=1, key='evy')
        with ev_m: ev_month = st.selectbox("予定月", options=[0] + list(range(1, 13)), format_func=lambda x: "未定" if x == 0 else f"{x}月", key='evm')
        with ev_i: ev_id = st.text_input("イベントID（例：2026-01）")
        with ev_n: ev_name = st.text_input("イベント名（例：夏合宿）")
        if st.form_submit_button("イベントを作成"):
            if ev_id and ev_name:
                df_ev = pd.concat([df_ev, pd.DataFrame([{
                    'イベントID': ev_id, 'イベント名': ev_name, '総予算': 0, '実績額': 0,
                    'is_included': True, 'is_completed': False,
                    '作成日': datetime.date.today().strftime('%Y-%m-%d'), '対象年': ev_year,
                    '予定月': ev_month
                }])], ignore_index=True)
                if update_events(df_ev):
                    st.rerun()

    st.write("---")
    st.subheader("イベント詳細内訳")
    if not df_ev.empty:
        df_ev_target_input = df_ev[df_ev['対象年'] == target_year_ui]
        ev_dict = dict(zip(
            [f"[{int(r['予定月'])}月] {r['イベント名']}" if 1 <= int(r['予定月']) <= 12 else f"[未定] {r['イベント名']}" for _, r in df_ev_target_input.iterrows()],
            df_ev_target_input['イベントID']
        )) if not df_ev_target_input.empty else {}
        if ev_dict:
            with st.form(key='ev_det_form', clear_on_submit=True):
                sel_ev_label = st.selectbox(f"イベントを選択 ({target_year_ui}年)", list(ev_dict.keys()))
                det_name = st.text_input("項目名（例：宿泊費）")
                det_amt_str = st.text_input("予算額（数式可 例: 3000*5）", value="0")
                if st.form_submit_button("内訳を追加"):
                    p_det = parse_math(det_amt_str)
                    if det_name and p_det is not None:
                        df_ev_details = pd.concat([df_ev_details, pd.DataFrame([{'イベントID': ev_dict[sel_ev_label], '項目名': det_name, '予算額': p_det}])], ignore_index=True)
                        if update_event_details(df_ev_details):
                            st.rerun()
        else: st.info(f"{target_year_ui}年のイベントがありません。先にイベントを登録してください。")

    st.write("---")
    st.subheader("🗑️ 登録データの削除")
    del_c1, del_c2, del_c3 = st.columns(3)
    with del_c1:
        df_fc_target = df_fc[df_fc['対象年'] == target_year_ui] if not df_fc.empty else pd.DataFrame()
        fc_list = df_fc_target['項目名'].tolist() if not df_fc_target.empty else []
        with st.form(key='del_fc_form'):
            del_fc_name = st.selectbox("削除する固定費用", fc_list if fc_list else ["データなし"])
            if st.form_submit_button("削除"):
                if fc_list and del_fc_name != "データなし":
                    df_fc = df_fc[~((df_fc['対象年'] == target_year_ui) & (df_fc['項目名'] == del_fc_name))]
                    if update_fixed_costs(df_fc):
                        st.rerun()

        df_inc_target = df_inc_det[df_inc_det['対象年'] == target_year_ui] if not df_inc_det.empty else pd.DataFrame()
        inc_list = df_inc_target['項目名'].tolist() if not df_inc_target.empty else []
        with st.form(key='del_inc_form'):
            del_inc_name = st.selectbox("削除する収入内訳", inc_list if inc_list else ["データなし"])
            if st.form_submit_button("削除"):
                if inc_list and del_inc_name != "データなし":
                    df_inc_det = df_inc_det[~((df_inc_det['対象年'] == target_year_ui) & (df_inc_det['項目名'] == del_inc_name))]
                    if update_income_details(df_inc_det):
                        st.rerun()

    with del_c2:
        df_ev_target = df_ev[df_ev['対象年'] == target_year_ui] if not df_ev.empty else pd.DataFrame()
        ev_dict_del = dict(zip(df_ev_target['イベント名'], df_ev_target['イベントID'])) if not df_ev_target.empty else {}
        with st.form(key='del_ev_form'):
            del_ev_name = st.selectbox("削除するイベント本体", list(ev_dict_del.keys()) if ev_dict_del else ["データなし"])
            if st.form_submit_button("削除 (内訳も連動)"):
                if ev_dict_del and del_ev_name != "データなし":
                    target_id = ev_dict_del[del_ev_name]
                    df_ev = df_ev[df_ev['イベントID'] != target_id]
                    if update_events(df_ev):
                        if not df_ev_details.empty:
                            df_ev_details = df_ev_details[df_ev_details['イベントID'] != target_id]
                            update_event_details(df_ev_details)
                        st.rerun()

    with del_c3:
        if ev_dict_del:
            sel_ev_for_det = st.selectbox("対象イベント", list(ev_dict_del.keys()), key='del_ev_sel')
            target_id_det = ev_dict_del[sel_ev_for_det]
            det_list = df_ev_details[df_ev_details['イベントID'] == target_id_det]['項目名'].tolist() if not df_ev_details.empty else []
            with st.form(key='del_det_form'):
                del_det_name = st.selectbox("削除するイベント内訳", det_list if det_list else ["データなし"])
                if st.form_submit_button("削除"):
                    if det_list and del_det_name != "データなし":
                        df_ev_details = df_ev_details[~((df_ev_details['イベントID'] == target_id_det) & (df_ev_details['項目名'] == del_det_name))]
                        if update_event_details(df_ev_details):
                            st.rerun()

# ==========================================
# タブ4：予算案確認（予定月・時系列自動ソート）
# ==========================================
with tab4:
    st.header("👁️ 予算案確認タブ")
    target_year_budget = st.selectbox("確認対象年", range(2025, 2035), index=target_year_ui-2025)
    
    base, target = 0, 0
    if not df_conf.empty:
        conf_y = df_conf[df_conf['対象年'] == target_year_budget]
        if not conf_y.empty: base, target = int(conf_y.iloc[0]['前年末貯蓄']), int(conf_y.iloc[0]['目標貯蓄'])
            
    income_total = 0
    df_inc_y = pd.DataFrame()
    if not df_inc_det.empty:
        df_inc_y = df_inc_det[df_inc_det['対象年'] == target_year_budget]
        income_total = int(df_inc_y['金額'].sum())
            
    available_total = (base + income_total) - target
    
    st.subheader("＜予算案＞")
    st.write(f"前年末貯蓄: {base:,}円 ... ①")
    st.markdown(f"**当年予測収入: {income_total:,}円 ... ②**")
    if not df_inc_y.empty:
        with st.expander("収入内訳"):
            for _, row in df_inc_y.iterrows(): st.write(f"・{row['項目名']}: {int(row['金額']):,}円")
                
    st.write(f"当年末目標貯蓄: {target:,}円 ... ③")
    st.markdown(f"**当年利用可能金額 (総額) : ① + ② - ③ = {available_total:,}円**")
    
    st.write("---")
    st.subheader("＜出費＞")
    fc_total = 0
    if not df_fc.empty:
        df_fc_y = df_fc[df_fc['対象年'] == target_year_budget]
        fc_total = int(df_fc_y['予算額'].sum())
        
    st.markdown(f"**固定費用: {fc_total:,}円**")
    if not df_fc.empty and not df_fc_y.empty:
        with st.expander("内訳"):
            for _, row in df_fc_y.iterrows(): st.write(f"・{row['項目名']}: {int(row['予算額']):,}円")
                
    st.write("") 
    ev_total_all = 0
    if not df_ev.empty:
        df_ev_y = sort_events_chronologically(df_ev[df_ev['対象年'] == target_year_budget])
        ev_display_data = []
        for _, ev_row in df_ev_y.iterrows():
            eid, ename = ev_row['イベントID'], ev_row['イベント名']
            m_val = int(ev_row['予定月'])
            month_tag = f"[{m_val}月]" if 1 <= m_val <= 12 else "[未定]"
            det_df = df_ev_details[df_ev_details['イベントID'] == eid] if not df_ev_details.empty else pd.DataFrame()
            ev_sum = int(det_df['予算額'].sum()) if not det_df.empty else 0
            ev_total_all += ev_sum
            ev_display_data.append((month_tag, ename, ev_sum, det_df))
            
        st.markdown(f"**イベント: {ev_total_all:,}円**")
        for month_tag, ename, ev_sum, det_df in ev_display_data:
            with st.expander(f"{month_tag} {ename}: {ev_sum:,}円"):
                with st.expander("内訳"):
                    if not det_df.empty:
                        for _, d_row in det_df.iterrows(): st.write(f"・{d_row['項目名']}: {int(d_row['予算額']):,}円")

    st.write("---")
    surplus_pool = available_total - fc_total - ev_total_all
    st.subheader(f"予算ベースの余剰プール: {surplus_pool:,}円")

# ==========================================
# タブ5：イベント状態制御（予定月の直接編集・自動ソート対応）
# ==========================================
with tab5:
    st.header("🎪 イベント状態制御 (予実管理)")
    st.caption("「予定月」（1〜12、0は未定）を編集して保存すると時系列順に自動並び替えされます。イベント完了時にチェックを入れると差分が余剰プールへ還元されます。")
    if not df_ev.empty:
        df_ev_year = sort_events_chronologically(df_ev[df_ev['対象年'] == target_year_ui].copy())
        if not df_ev_year.empty:
            edited_ev = st.data_editor(
                df_ev_year,
                column_config={
                    "予定月": st.column_config.NumberColumn("予定月", min_value=0, max_value=12, step=1, format="%d月"),
                    "is_included": st.column_config.CheckboxColumn("シミュレーション(ON)"),
                    "is_completed": st.column_config.CheckboxColumn("イベント完了(差分還元)"),
                },
                disabled=["イベントID", "イベント名", "対象年", "総予算", "実績額", "作成日"],
                use_container_width=True, hide_index=True
            )
            if st.button("🔄 予定月・完了状態を保存して並び替え"):
                for _, row in edited_ev.iterrows():
                    df_ev.loc[df_ev['イベントID'] == row['イベントID'], ['予定月', 'is_included', 'is_completed']] = [int(row['予定月']), row['is_included'], row['is_completed']]
                df_ev = sort_events_chronologically(df_ev)
                if update_events(df_ev):
                    st.success("予定月・完了状態を更新し、時系列順に並び替えました。")
                    st.rerun()
        else: st.info(f"{target_year_ui}年に登録されているイベントはありません。")
    else: st.info("現在登録されているイベントはありません。")

# ==========================================
# タブ6：年次移行アシスト（投資口座の除外選択付き）
# ==========================================
with tab6:
    st.header("🔄 年次移行アシスト（翌年セットアップ）")
    st.caption("当年の実績（選択した財源の残高合計）と継続項目（固定費・収入内訳・未完了イベント）を、翌年の予算データへ安全に引き継ぎます。")

    mc1, mc2 = st.columns(2)
    with mc1:
        from_year = st.number_input("移行元の年（今年）", min_value=2020, max_value=2050, value=target_year_ui, step=1, key="mig_from")
    with mc2:
        to_year = st.number_input("移行先の年（来年）", min_value=2021, max_value=2051, value=from_year + 1, step=1, key="mig_to")

    st.write("---")
    st.subheader(f"1. {from_year}年の着地サマリ（引き継ぎ元の財源選択）")
    balances_dict = state.get('balances', {})
    current_total_assets = int(state['total_assets'])

    # SBI証券などの投資口座を初期状態で除外できるチェック式マルチセレクト
    default_selected_sources = [
        name for name in balances_dict.keys()
        if "SBI" not in name.upper() and "証券" not in name and "NISA" not in name.upper()
    ]
    selected_sources_for_carry = st.multiselect(
        f"{to_year}年の「前年末貯蓄」に含める財源",
        options=list(balances_dict.keys()),
        default=default_selected_sources
    )
    carry_over_assets = sum(int(balances_dict[name]) for name in selected_sources_for_carry)

    sc1, sc2 = st.columns(2)
    sc1.metric("総資産額（全財源合計）", f"¥{current_total_assets:,}")
    sc2.metric("前年末貯蓄への引き継ぎ額（選択分のみ）", f"¥{carry_over_assets:,}")
    st.caption("※SBI証券やNISAなどの投資口座は自動で初期除外されます（手動で付け外し可能）。")

    existing_conf_to = df_conf[df_conf['対象年'] == to_year] if not df_conf.empty else pd.DataFrame()
    if not existing_conf_to.empty:
        st.warning(f"⚠️ すでに {to_year}年のベース設定（前年末貯蓄: ¥{int(existing_conf_to.iloc[0]['前年末貯蓄']):,} / 目標貯蓄: ¥{int(existing_conf_to.iloc[0]['目標貯蓄']):,}）が登録されています。実行するとベース設定は上書きされます。")

    st.write("---")
    st.subheader(f"2. {to_year}年の引き継ぎ内容を設定")
    with st.form(key='migration_form'):
        col_mb, col_mt = st.columns(2)
        with col_mb:
            mig_base_str = st.text_input(f"{to_year}年の前年末貯蓄（数式可）", value=str(carry_over_assets))
        with col_mt:
            mig_target_str = st.text_input(f"{to_year}年の目標貯蓄（数式可）", value="0")

        st.markdown("**コピーする項目を選択**")
        copy_fc = st.checkbox(f"固定費用（{from_year}年の登録分を {to_year}年へ複製）", value=True)
        copy_inc = st.checkbox(f"当年予測収入内訳（{from_year}年の登録分を {to_year}年へ複製）", value=True)
        copy_incomplete_ev = st.checkbox(f"未完了イベント（{from_year}年の未完了分を {to_year}年へ繰越コピー）", value=False)

        submitted_mig = st.form_submit_button(f"🚀 {to_year}年の初期セットアップを実行")

        if submitted_mig:
            p_mig_base = parse_math(mig_base_str)
            p_mig_target = parse_math(mig_target_str)

            if p_mig_base is None or p_mig_target is None:
                st.error("金額または数式が不正です。")
            else:
                updated_msgs = []

                df_conf_new = df_conf[df_conf['対象年'] != to_year].copy()
                df_conf_new = pd.concat([df_conf_new, pd.DataFrame([{
                    '対象年': to_year,
                    '前年末貯蓄': p_mig_base,
                    '予測収入': 0,
                    '目標貯蓄': p_mig_target
                }])], ignore_index=True)
                if update_config(df_conf_new):
                    updated_msgs.append(f"ベース設定（前年末貯蓄: ¥{p_mig_base:,} / 目標貯蓄: ¥{p_mig_target:,}）")

                if copy_fc and not df_fc.empty:
                    src_fc = df_fc[df_fc['対象年'] == from_year].copy()
                    existing_fc_names = set(df_fc[df_fc['対象年'] == to_year]['項目名'].tolist())
                    src_fc = src_fc[~src_fc['項目名'].isin(existing_fc_names)]
                    if not src_fc.empty:
                        src_fc['対象年'] = to_year
                        df_fc_new = pd.concat([df_fc, src_fc], ignore_index=True)
                        if update_fixed_costs(df_fc_new):
                            updated_msgs.append(f"固定費用 {len(src_fc)}件")

                if copy_inc and not df_inc_det.empty:
                    src_inc = df_inc_det[df_inc_det['対象年'] == from_year].copy()
                    existing_inc_names = set(df_inc_det[df_inc_det['対象年'] == to_year]['項目名'].tolist())
                    src_inc = src_inc[~src_inc['項目名'].isin(existing_inc_names)]
                    if not src_inc.empty:
                        src_inc['対象年'] = to_year
                        df_inc_new = pd.concat([df_inc_det, src_inc], ignore_index=True)
                        if update_income_details(df_inc_new):
                            updated_msgs.append(f"予測収入内訳 {len(src_inc)}件")

                if copy_incomplete_ev and not df_ev.empty:
                    inc_evs = df_ev[(df_ev['対象年'] == from_year) & (df_ev['is_completed'] == False)].copy()
                    if not inc_evs.empty:
                        new_ev_rows = []
                        new_det_rows = []
                        existing_ev_ids = set(df_ev['イベントID'].tolist())
                        for _, row in inc_evs.iterrows():
                            old_id = str(row['イベントID'])
                            new_id = f"{to_year}-{old_id}"
                            if new_id in existing_ev_ids:
                                continue
                            new_ev_rows.append({
                                'イベントID': new_id,
                                'イベント名': row['イベント名'],
                                '総予算': int(row['総予算']),
                                '実績額': 0,
                                'is_included': bool(row['is_included']),
                                'is_completed': False,
                                '作成日': datetime.date.today().strftime('%Y-%m-%d'),
                                '対象年': to_year,
                                '予定月': int(row['予定月'])
                            })
                            if not df_ev_details.empty:
                                old_dets = df_ev_details[df_ev_details['イベントID'] == old_id].copy()
                                if not old_dets.empty:
                                    old_dets['イベントID'] = new_id
                                    new_det_rows.append(old_dets)

                        if new_ev_rows:
                            df_ev_new = pd.concat([df_ev, pd.DataFrame(new_ev_rows)], ignore_index=True)
                            if update_events(df_ev_new):
                                updated_msgs.append(f"未完了イベント {len(new_ev_rows)}件")
                            if new_det_rows:
                                df_det_new = pd.concat([df_ev_details] + new_det_rows, ignore_index=True)
                                update_event_details(df_det_new)

                if updated_msgs:
                    st.success(f"{to_year}年のセットアップ完了: " + "、".join(updated_msgs))
                    st.info(f"サイドバーの「📅 基準年」を {to_year} に切り替えると確認できます。")
                else:
                    st.info("新規にコピーされた項目はありませんでした（すでに同名の項目が存在する可能性があります）。")
