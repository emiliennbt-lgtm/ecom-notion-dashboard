import os
import re
import pandas as pd
import streamlit as st
import altair as alt
from notion_client import Client
from datetime import datetime, timedelta
from dateutil import tz

# ===================== CONFIG =====================
NOTION_API_KEY = os.getenv("NOTION_API_KEY", "")
NOTION_DATABASE_ID = os.getenv("NOTION_DATABASE_ID", "")  # 32 chars, no dashes

LOCAL_TZ = tz.gettz("Asia/Bangkok")

# Optional: force exact property names if you prefer (leave "" to auto-detect)
PREFERRED_FIELD_NAMES = {
    "date": "Date",
    "revenue": "CA",
    "ad_spend": "",      # e.g. "FACEBOOK ADS" if you have it
    "cogs": "",          # e.g. "∑ COUT ..."
    "fees_processing": "",  # e.g. "∑ Frais P ..."
    "fees_other": "",       # e.g. "∑ Frais A ..."
    "orders": "",        # if you track orders
    "conv_rate": "",     # "Taux de conv"
    # You may have extra columns like "# Product 1/2/3" – the app will list them
}

# ===================== HELPERS =====================
def _df_debug(df):
    with st.expander("🔎 Debug (columns detected)"):
        st.write(df.head())
        st.write("Columns:", list(df.columns))

def _extract_number(prop):
    try:
        if prop is None:
            return None
        if "number" in prop and prop["number"] is not None:
            return float(prop["number"])
    except Exception:
        pass
    return None

def _extract_date(prop):
    try:
        if prop and prop.get("date") and prop["date"].get("start"):
            return pd.to_datetime(prop["date"]["start"]).date()
    except Exception:
        pass
    return None

def _normalize_name(s):
    s = (s or "").lower()
    s = s.replace("é", "e").replace("è", "e").replace("ê", "e").replace("à","a").replace("â","a")
    s = s.replace("ô","o").replace("î","i").replace("ï","i").replace("ù","u").replace("ç","c")
    s = re.sub(r"[^a-z0-9# ]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s

def _auto_pick(property_dict, prefer_exact=""):
    """Pick a numeric property by heuristics. prefer_exact can force a name."""
    if prefer_exact:
        return prefer_exact if prefer_exact in property_dict else None
    names = list(property_dict.keys())
    norm = {n: _normalize_name(n) for n in names}
    # Heuristics in French/English
    candidates = [
        ("revenue", ["ca", "chiffre d affaires", "revenue", "sales", "turnover"]),
        ("ad_spend", ["facebook", "ads", "ad spend", "pub", "spend"]),
        ("cogs", ["cout", "cogs", "cost of goods"]),
        ("fees_processing", ["frais p", "processing", "stripe", "paypal"]),
        ("fees_other", ["frais a", "autres frais", "fees other", "abonnement", "subs"]),
        ("orders", ["orders", "commandes", "nbr commandes"]),
        ("conv_rate", ["taux de conv", "conversion", "conv rate"]),
        ("date", ["date"]),
    ]
    return names, norm, candidates

def _find_match(property_dict, prefer_exact, key):
    if prefer_exact:
        return prefer_exact if prefer_exact in property_dict else None
    names, norm, candidates = _auto_pick(property_dict)
    for label, patterns in candidates:
        if label == key:
            for n in names:
                txt = norm[n]
                if any(p in txt for p in patterns):
                    return n
    return None

def notion_fetch_all(client, db_id):
    results = []
    start_cursor = None
    while True:
        resp = client.databases.query(
            **{"database_id": db_id, **({"start_cursor": start_cursor} if start_cursor else {})}
        )
        results.extend(resp["results"])
        if not resp.get("has_more"):
            break
        start_cursor = resp.get("next_cursor")
    return results

@st.cache_data(ttl=60*15)
def load_data():
    if not NOTION_API_KEY or not NOTION_DATABASE_ID:
        raise RuntimeError("Secrets NOTION_API_KEY / NOTION_DATABASE_ID manquants.")
    notion = Client(auth=NOTION_API_KEY)
    rows = notion_fetch_all(notion, NOTION_DATABASE_ID)
    if not rows:
        return pd.DataFrame()

    # Auto-map properties
    props0 = rows[0]["properties"]
    prop_names = list(props0.keys())

    name_date   = _find_match(props0, PREFERRED_FIELD_NAMES.get("date",""), "date") or "Date"
    name_rev    = _find_match(props0, PREFERRED_FIELD_NAMES.get("revenue",""), "revenue")
    name_spend  = _find_match(props0, PREFERRED_FIELD_NAMES.get("ad_spend",""), "ad_spend")
    name_cogs   = _find_match(props0, PREFERRED_FIELD_NAMES.get("cogs",""), "cogs")
    name_feeP   = _find_match(props0, PREFERRED_FIELD_NAMES.get("fees_processing",""), "fees_processing")
    name_feeA   = _find_match(props0, PREFERRED_FIELD_NAMES.get("fees_other",""), "fees_other")
    name_orders = _find_match(props0, PREFERRED_FIELD_NAMES.get("orders",""), "orders")
    name_conv   = _find_match(props0, PREFERRED_FIELD_NAMES.get("conv_rate",""), "conv_rate")

    data = []
    for r in rows:
        p = r["properties"]
        d = {
            "date": _extract_date(p.get(name_date)),
            "revenue": _extract_number(p.get(name_rev)) if name_rev else None,
            "ad_spend": _extract_number(p.get(name_spend)) if name_spend else 0.0,
            "cogs": _extract_number(p.get(name_cogs)) if name_cogs else 0.0,
            "fees_processing": _extract_number(p.get(name_feeP)) if name_feeP else 0.0,
            "fees_other": _extract_number(p.get(name_feeA)) if name_feeA else 0.0,
            "orders": _extract_number(p.get(name_orders)) if name_orders else None,
            "conv_rate": _extract_number(p.get(name_conv)) if name_conv else None,
        }
        if d["date"]:
            data.append(d)

    if not data:
        return pd.DataFrame()

    df = pd.DataFrame(data).sort_values("date")
    # Defaults
    df["revenue"] = df["revenue"].fillna(0.0)
    df["ad_spend"] = df["ad_spend"].fillna(0.0)
    df["cogs"] = df["cogs"].fillna(0.0)
    df["fees_processing"] = df["fees_processing"].fillna(0.0)
    df["fees_other"] = df["fees_other"].fillna(0.0)

    df["fees_total"] = df["fees_processing"] + df["fees_other"]
    df["profit"] = df["revenue"] - df["ad_spend"] - df["cogs"] - df["fees_total"]
    df["roas"] = df.apply(lambda x: (x["revenue"]/x["ad_spend"]) if x["ad_spend"]>0 else None, axis=1)
    df["margin_%"] = df.apply(lambda x: (x["profit"]/x["revenue"]*100) if x["revenue"]>0 else None, axis=1)
    df["aov"] = df.apply(lambda x: (x["revenue"]/x["orders"]) if (x.get("orders") and x["orders"]>0) else None, axis=1)

    for col in ["revenue","ad_spend","profit"]:
        df[f"{col}_7d"] = df[col].rolling(7).sum()
        df[f"{col}_30d"] = df[col].rolling(30).sum()

    # Keep useful order
    cols = ["date","revenue","ad_spend","cogs","fees_processing","fees_other","fees_total",
            "profit","roas","margin_%","orders","aov","conv_rate",
            "revenue_7d","revenue_30d","ad_spend_7d","ad_spend_30d","profit_7d","profit_30d"]
    df = df[[c for c in cols if c in df.columns]]
    return df

# ===================== UI =====================
st.set_page_config(page_title="E‑com Daily Dashboard", layout="wide")
st.title("📊 E‑com Daily Dashboard (Notion → Auto)")

try:
    df = load_data()
except Exception as e:
    st.error(f"Erreur de chargement : {e}")
    st.stop()

if df.empty:
    st.info("Aucune donnée récupérée. Vérifie le partage de la database à l'intégration et les secrets.")
    st.stop()

min_date, max_date = df["date"].min(), df["date"].max()

c1, c2 = st.columns(2)
with c1: st.caption(f"Période: {min_date} → {max_date}")
with c2:
    now = datetime.now(tz=LOCAL_TZ).strftime("%Y-%m-%d %H:%M")
    st.caption(f"Dernière mise à jour: {now} (heure Bangkok)")

# Filters
f1, f2 = st.columns(2)
with f1:
    start = st.date_input("Début", value=max(min_date, max_date - timedelta(days=30)), min_value=min_date, max_value=max_date)
with f2:
    end = st.date_input("Fin", value=max_date, min_value=min_date, max_value=max_date)

fdf = df[(df["date"]>=pd.to_datetime(start)) & (df["date"]<=pd.to_datetime(end))].copy()

# KPIs
def _fmt_eur(x):
    try:
        return f"{x:,.0f} €".replace(",", " ").replace("."," ")
    except Exception:
        return "—"

k1,k2,k3,k4,k5 = st.columns(5)
rev = fdf["revenue"].sum()
spend = fdf["ad_spend"].sum()
profit = fdf["profit"].sum()
roas = (rev/spend) if spend>0 else None
margin = (profit/rev*100) if rev>0 else None
with k1: st.metric("Chiffre d'affaires", _fmt_eur(rev))
with k2: st.metric("Ad Spend", _fmt_eur(spend))
with k3: st.metric("Profit", _fmt_eur(profit))
with k4: st.metric("ROAS", f"{roas:.2f}x" if roas else "—")
with k5: st.metric("Marge %", f"{margin:.1f}%" if margin else "—")

# Charts
base = alt.Chart(fdf).encode(x="date:T").properties(height=260)

st.subheader("Revenu vs Spend (jour)")
st.altair_chart(
    alt.layer(
        base.mark_line().encode(y="revenue:Q", tooltip=["date","revenue","ad_spend","profit","roas","margin_%"]),
        base.mark_line().encode(y="ad_spend:Q")
    ).resolve_scale(y='independent'),
    use_container_width=True
)

st.subheader("Profit (jour) + Rolling 7/30")
st.altair_chart(
    alt.layer(
        base.mark_bar().encode(y="profit:Q", tooltip=["date","profit"]),
        base.mark_line().encode(y="profit_7d:Q"),
        base.mark_line().encode(y="profit_30d:Q")
    ),
    use_container_width=True
)

if "aov" in fdf.columns and fdf["aov"].notna().any():
    st.subheader("AOV (panier moyen)")
    st.altair_chart(base.mark_line().encode(y="aov:Q"), use_container_width=True)

st.subheader("Table détaillée")
st.dataframe(fdf.round(2), use_container_width=True)

st.caption("Astuce : si les mauvaises colonnes sont détectées, renseigne les noms exacts dans PREFERRED_FIELD_NAMES au début du fichier.")
