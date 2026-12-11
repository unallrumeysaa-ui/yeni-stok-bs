import csv
import inspect
import io
import math
import textwrap
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

import matplotlib.pyplot as plt
import pandas as pd
import numpy as np
import plotly.graph_objects as go
import streamlit as st

# ==========================================
# SAYFA AYARLARI
# ==========================================
st.set_page_config(
    page_title="Perakendeci Stok Bilgi Sistemi",
    page_icon="📦",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Kurumsal renk paleti
LACIVERT = "#0B2545"
MAVI = "#1F4E79"
ACIK_MAVI = "#8DA9C4"
KIRMIZI = "#B23A48"
GRI = "#5B6776"

# Ek operasyonel maliyet seçenekleri
SECENEK_SIP = "Sipariş maliyetine ek maliyet (D/Q üzerinden hesaplanır)"
SECENEK_DEPO = "Depolama maliyetine ek maliyet (stok seviyesi üzerinden hesaplanır)"
BAZ_ORT = "Ortalama stok üzerinden (Ī)"
BAZ_MAKS = "Maksimum stok üzerinden (I_max)"

# Para birimleri: kod -> (seçenek etiketi, rapordaki adı)
PARA_BIRIMLERI = {
    "TL": ("₺ TL", "Türk Lirası (TL)"),
    "USD": ("$ USD", "ABD Doları (USD)"),
    "EUR": ("€ EUR", "Euro (EUR)"),
}


def genis(fonk):
    """Streamlit sürümüne göre tam genişlik parametresini döndürür."""
    try:
        if "width" in inspect.signature(fonk).parameters:
            return {"width": "stretch"}
    except (TypeError, ValueError):
        pass
    return {"use_container_width": True}


def _degeri_sakla(anahtar):
    st.session_state[anahtar] = st.session_state["_" + anahtar]


def sayi_girisi(etiket, anahtar, varsayilan, **kwargs):
    """Etiketi değişse de (ör. para birimi değiştirildiğinde) girilen değeri koruyan st.number_input.
    Bazı Streamlit sürümleri etiketi değişen alanı yeni alan sayıp sıfırladığından değer kalıcı bir
    anahtarda saklanır ve her çalıştırmada alana geri yüklenir (Streamlit belgelerindeki yöntem)."""
    if anahtar not in st.session_state:
        st.session_state[anahtar] = varsayilan
    st.session_state["_" + anahtar] = st.session_state[anahtar]
    return st.number_input(etiket, key="_" + anahtar, on_change=_degeri_sakla, args=(anahtar,), **kwargs)


# ==========================================
# OPTİMİZASYON FONKSİYONLARI
# a : toplam sipariş maliyeti (A + A_ek), g : ek depolama maliyeti [para birimi/adet-yıl]
# ==========================================
def model4_coz(D, a, h, g, baz, h_baz=BAZ_ORT):
    """Model 4 (Klasik EOQ). Ortalama stok (Ī = Q/2) üzerinden hesaplanan maliyet h_etkin'e bir kez,
    maksimum stok (I_max = Q) üzerinden hesaplanan maliyet iki kez girer. Ör. h ortalama stok esaslıyken
    g ortalama stok tabanında h_etkin = h + g, maksimum stok tabanında h_etkin = h + 2g olur.
    baz: ek depolama maliyetinin (g), h_baz: stokta bulundurma maliyetinin (h) esası."""
    h_etkin = (h if h_baz == BAZ_ORT else 2 * h) + (g if baz == BAZ_ORT else 2 * g)
    return math.sqrt((2 * D * a) / h_etkin)


def model3_coz(D, a, h, g, baz, pi_hat, pi, h_baz=BAZ_ORT):
    """Model 3 (Sonradan karşılamalı). (Q, b, hata_kodu) döndürür.
    baz: ek depolama maliyetinin (g), h_baz: stokta bulundurma maliyetinin (h) esası."""
    if h_baz == BAZ_MAKS:
        # Stokta bulundurma maliyeti maksimum stok (Q - b) üzerinden. Ek depolama maliyetindeki gibi türevler
        # sıfıra eşitlenir; alfa = Ī üzerinden, beta = I_max üzerinden hesaplanan birim maliyetlerin toplamı:
        #   K = aD/Q + alfa(Q-b)²/2Q + beta(Q-b) + π̂b²/2Q + πDb/Q
        #   Q*² = [2aD(alfa+π̂) - (πD)²] / [π̂(alfa+2beta) - beta²] ,  b* = [(alfa+beta)Q* - πD] / (alfa+π̂)
        alfa = g if baz == BAZ_ORT else 0.0
        beta = h + (g if baz == BAZ_MAKS else 0.0)
        pay = 2 * a * D * (alfa + pi_hat) - (pi * D) ** 2
        payda = pi_hat * (alfa + 2 * beta) - beta ** 2
        if pay <= 0:
            return None, None, "ekonomik_degil"
        if payda <= 0:
            # İç optimum yok (beta, π̂'ye göre çok büyük). pay > 0 iken bu durumda hiç stok tutmamak
            # (talebin tamamını sonradan karşılamak) hiç bekletmemekten (Model 4) her zaman daha ucuzdur.
            return None, None, "stok_yok"
        Q = math.sqrt(pay / payda)
        b = ((alfa + beta) * Q - pi * D) / (alfa + pi_hat)
        if b >= Q:
            return None, None, "stok_yok"
    elif baz == BAZ_MAKS and g > 0:
        # Ek depolama maliyeti maksimum stok (Q - b) üzerinden
        pay = 2 * a * D * (h + pi_hat) - (pi * D) ** 2
        payda = pi_hat * (h + 2 * g) - g ** 2
        if pay <= 0 or payda <= 0:
            return None, None, "ekonomik_degil"
        Q = math.sqrt(pay / payda)
        b = ((h + g) * Q - pi * D) / (h + pi_hat)
        if b >= Q:
            return None, None, "stok_yok"
    else:
        # Ek depolama maliyeti ortalama stok üzerinden: h yerine (h + g)
        h_e = h + g
        kok_ici = ((2 * a * D) / h_e) - (((pi * D) ** 2) / (h_e * (h_e + pi_hat)))
        if kok_ici <= 0:
            return None, None, "ekonomik_degil"
        Q = math.sqrt(kok_ici) * math.sqrt((h_e + pi_hat) / pi_hat)
        b = (h_e * Q - pi * D) / (h_e + pi_hat)
    return Q, b, None


def tam_sayiya_yuvarla(x):
    """Yarım yukarı yuvarlama: ondalık kısım 0,5 ve üzeriyse bir üst, 0,5'ten küçükse bir alt
    tam sayıya yuvarlar (ör. 182,5 → 183 ; 182,49 → 182).
    Python'un round() fonksiyonu ve f"{x:.0f}" biçimi 'bankacı yuvarlaması' yaptığından
    (182,5 → 182) Decimal + ROUND_HALF_UP kullanılır. round(x, 9) adımı kayan nokta
    hatalarını temizler (ör. 182,49999999999997 → 182,5)."""
    return int(Decimal(repr(round(x, 9))).to_integral_value(rounding=ROUND_HALF_UP))


# ==========================================
# KURUMSAL TEMA (CSS)
# ==========================================
st.markdown(
    f"""
    <style>
    #MainMenu, footer {{ visibility: hidden; }}

    .block-container {{
        padding-top: 2rem;
        padding-bottom: 3rem;
        max-width: 1280px;
    }}

    /* Üst başlık bandı */
    .hero {{
        background: linear-gradient(120deg, {LACIVERT} 0%, {MAVI} 100%);
        color: #FFFFFF;
        padding: 1.6rem 2rem;
        border-radius: 10px;
        margin-bottom: 1.4rem;
    }}
    .hero h1 {{
        color: #FFFFFF;
        font-size: 1.7rem;
        font-weight: 700;
        margin: 0 0 0.3rem 0;
        padding: 0;
        letter-spacing: 0.2px;
    }}
    .hero p {{
        color: #D6E2F0;
        font-size: 0.97rem;
        margin: 0;
    }}

    /* Seçili model rozeti */
    .rozet {{
        display: inline-block;
        background: #E3ECF6;
        color: {MAVI};
        border: 1px solid #C5D5E8;
        padding: 0.25rem 0.8rem;
        border-radius: 999px;
        font-size: 0.85rem;
        font-weight: 600;
        margin-bottom: 0.8rem;
    }}

    /* Bölüm başlıkları */
    h2, h3 {{
        color: {LACIVERT};
        font-weight: 650;
    }}
    .bolum {{
        color: {LACIVERT};
        font-size: 1.05rem;
        font-weight: 650;
        border-bottom: 2px solid #D5DEE9;
        padding-bottom: 0.35rem;
        margin: 1.4rem 0 0.9rem 0;
    }}

    /* Metrik kartları */
    div[data-testid="stMetric"] {{
        background: #FFFFFF;
        border: 1px solid #DDE3EA;
        border-left: 4px solid {MAVI};
        border-radius: 8px;
        padding: 0.9rem 1rem;
        box-shadow: 0 1px 3px rgba(11, 37, 69, 0.06);
    }}
    div[data-testid="stMetric"] label,
    div[data-testid="stMetricLabel"] p {{
        color: {GRI};
        font-size: 0.82rem;
        font-weight: 600;
    }}
    div[data-testid="stMetricValue"] {{
        color: {LACIVERT};
        font-weight: 700;
    }}

    /* Yan menü */
    section[data-testid="stSidebar"] {{
        border-right: 1px solid #D5DEE9;
    }}
    section[data-testid="stSidebar"] h2,
    section[data-testid="stSidebar"] h3 {{
        font-size: 1.0rem;
        color: {LACIVERT};
    }}

    /* Butonlar */
    div.stButton > button[kind="primary"] {{
        background: {MAVI};
        border: 1px solid {MAVI};
        color: #FFFFFF;
        font-weight: 600;
        border-radius: 6px;
        padding: 0.55rem 1rem;
    }}
    div.stButton > button[kind="primary"]:hover {{
        background: {LACIVERT};
        border-color: {LACIVERT};
    }}

    /* Sekmeler */
    button[data-baseweb="tab"] {{
        font-weight: 600;
    }}

    /* Boş durum kartı */
    .bos-durum {{
        background: #FFFFFF;
        border: 1px dashed #B9C7D9;
        border-radius: 10px;
        padding: 2.2rem 1.5rem;
        text-align: center;
        color: {GRI};
    }}
    .bos-durum b {{ color: {LACIVERT}; }}
    </style>
    """,
    unsafe_allow_html=True,
)

# ==========================================
# BAŞLIK
# ==========================================
st.markdown(
    """
    <div class="hero">
        <h1>Perakendeci Stok Modelleri Bilgi Sistemi</h1>
        <p>Probleminize uygun modeli belirleyin, parametreleri girin ve optimum sipariş politikasını tek adımda elde edin.</p>
    </div>
    """,
    unsafe_allow_html=True,
)

# ==========================================
# YAN MENÜ: MODEL SEÇİMİ VE PARAMETRELER
# ==========================================
def ornek_yukle(model):
    # Callback: ana widget'lar oluşturulmadan önce oturum değerlerini günceller.
    st.session_state.update({
        "ana_model": ("Sonradan karşılama yapılmaz (Model 4 - Klasik EOQ)" if model == 4 else
                      "Sonradan karşılama (yoksatma) yapılır (Model 3 - Perakendeci Modeli)"),
        "ana_pi": "Yalnızca zamana bağlı maliyet uygulanır (π̂)" if model == 3 else
                  "Zamana bağlı (π̂) ve zamandan bağımsız (π) maliyet birlikte uygulanır",
        "ana_pb": "TL", "ana_D": 1000.0, "ana_h_baz": BAZ_ORT,
        "ana_h_durumu": "Birim depolama maliyeti doğrudan girilecek (h)",
        "ana_i": 20.0, "ana_ek": [], "ana_ek_baz": BAZ_ORT,
        "A": 100.0, "h": 5.0, "C_opsiyonel": 0.0, "C":25.0,
        "pi_hat": 15.0, "pi": 2.0, "A_ek":50.0, "g":1.0,
        "hesaplandi": False,
    })
    # Model 3'ün her iki yoksatma maliyetli örneği de seçilebilir.
    if model == 33:
        st.session_state["pi"] = 0.5


with st.sidebar:
    with st.expander("Hazır örnek problemler"):
        st.caption("Örnek değerler mevcut girişlerin yerine yüklenir; kaydedilmiş senaryolar korunur.")
        st.button("Model 4 · Klasik EOQ", on_click=ornek_yukle, args=(4,), key="ornek4")
        st.button("Model 3 · π = 0", on_click=ornek_yukle, args=(3,), key="ornek3")
        st.button("Model 3 · π > 0", on_click=ornek_yukle, args=(33,), key="ornek33")
    st.markdown("### 1. Adım: Stok ve Yoksatma Politikası")

    sonradan_karsilama = st.radio(
        "Stok tükenmesi durumunda işletme politikası nedir?",
        (
            "Sonradan karşılama yapılmaz (Model 4 - Klasik EOQ)",
            "Sonradan karşılama (yoksatma) yapılır (Model 3 - Perakendeci Modeli)",
        ),
        key="ana_model",
    )

    pi_var_mi = False
    if "Model 3" in sonradan_karsilama:
        pi_durumu = st.radio(
            "Sonradan karşılama (yoksatma) maliyet yapısı nasıl işliyor?",
            (
                "Yalnızca zamana bağlı maliyet uygulanır (π̂)",
                "Zamana bağlı (π̂) ve zamandan bağımsız (π) maliyet birlikte uygulanır",
            ),
            key="ana_pi",
        )
        if "birlikte" in pi_durumu:
            pi_var_mi = True

    st.divider()
    st.markdown("### 2. Adım: İşletme ve Maliyet Parametreleri")

    pb = st.radio(
        "Para birimi",
        tuple(PARA_BIRIMLERI),
        format_func=lambda kod: PARA_BIRIMLERI[kod][0],
        horizontal=True,
        key="ana_pb",
        help="Tüm maliyetleri seçilen para biriminde girin; kur dönüşümü yapılmaz. Para birimi Q* ve b*'yi "
        "değiştirmez, yalnızca maliyetlerin hangi birimle gösterileceğini belirler.",
    )

    D = st.number_input("Yıllık Talep (D) [adet/yıl]", min_value=0.01, value=1000.0, step=50.0, key="ana_D")
    A = sayi_girisi(f"Sipariş Verme Maliyeti (A) [{pb}/sipariş]", "A", 100.0, min_value=0.01, step=10.0)

    h_baz = st.radio(
        "Stokta bulundurma maliyeti hangi stok seviyesi baz alınarak hesaplansın?",
        (BAZ_ORT, BAZ_MAKS),
        key="ana_h_baz",
        help="Ortalama stok: h·Ī  |  Maksimum stok: h·I_max (depolama maliyeti en yüksek stok düzeyine göre oluşuyorsa).",
    )

    h_durumu = st.radio(
        "Depolama maliyeti (h) hangi esasa göre belirlensin?",
        (
            "Birim depolama maliyeti doğrudan girilecek (h)",
            "Birim maliyetin belli bir oranı olarak hesapla (h = i × C)",
        ),
        key="ana_h_durumu",
    )

    if "doğrudan" in h_durumu:
        h = sayi_girisi(f"Stokta Bulundurma Maliyeti (h) [{pb}/adet-yıl]", "h", 5.0, min_value=0.01, step=0.5)
        C = sayi_girisi(
            f"Birim Satın Alma Maliyeti (C) [{pb}/adet] (Opsiyonel)",
            "C_opsiyonel",
            0.0,
            min_value=0.0,
            step=1.0,
            help="Problemde satın alma maliyeti verilmemişse veya toplama dahil edilmeyecekse 0 bırakın.",
        )
    else:
        C = sayi_girisi(f"Birim Satın Alma Maliyeti (C) [{pb}/adet]", "C", 25.0, min_value=0.01, step=1.0)
        i_yuzde = st.number_input(
            "Stokta Bulundurma Maliyet Oranı (i) [%]",
            min_value=0.01,
            max_value=1000.0,
            value=20.0,
            step=1.0,
            help="Örneğin %20 için 20 yazın.",
            key="ana_i",
        )
        i_oran = i_yuzde / 100.0
        h = i_oran * C
        st.info(f"Hesaplanan h = i × C = {i_oran:.2f} × {C:.2f} = *{h:.4f} {pb}/adet-yıl*")

    if "Model 3" in sonradan_karsilama:
        pi_hat = sayi_girisi(
            f"Zamana Bağlı Sonradan Karşılama Maliyeti (π̂) [{pb}/adet-yıl]", "pi_hat", 15.0, min_value=0.01, step=1.0
        )
        if pi_var_mi:
            pi_sabit = sayi_girisi(
                f"Zamandan Bağımsız Sonradan Karşılama Maliyeti (π) [{pb}/adet]", "pi", 2.0, min_value=0.0, step=0.5
            )
        else:
            pi_sabit = 0.0

    st.divider()
    st.markdown("### 3. Adım: Ek Operasyonel Maliyetler (Nakliye, Ek Depo vb.)")

    ek_secimler = st.multiselect(
        "Hangi maliyet kalemlerine ek operasyonel maliyet uygulanıyor?",
        [SECENEK_SIP, SECENEK_DEPO],
        default=[],
        placeholder="Ek maliyet yoksa boş bırakınız",
        key="ana_ek",
        help="Her iki kalem de aynı anda seçilebilir. Seçim yapılmazsa ek maliyet hesaba katılmaz.",
    )
    siparis_ek_var = SECENEK_SIP in ek_secimler
    depo_ek_var = SECENEK_DEPO in ek_secimler

    A_ek = 0.0
    g_ek = 0.0
    ek_baz = BAZ_ORT

    if siparis_ek_var:
        A_ek = sayi_girisi(
            f"Ek Sipariş Maliyeti (A_ek) [{pb}/sipariş]",
            "A_ek",
            50.0,
            min_value=0.0,
            step=10.0,
            help="Nakliye, gümrükleme gibi her siparişte oluşan ek maliyet. Yıllık tutar (D/Q)·A_ek olarak hesaplanır.",
        )
    if depo_ek_var:
        g_ek = sayi_girisi(
            f"Ek Depolama Maliyeti (g) [{pb}/adet-yıl]",
            "g",
            1.0,
            min_value=0.0,
            step=0.5,
            help="Ek depo kiralama, sigorta gibi stok miktarına bağlı ek maliyet.",
        )
        ek_baz = st.radio(
            "Ek depolama maliyeti hangi stok seviyesi baz alınarak hesaplansın?",
            (BAZ_ORT, BAZ_MAKS),
            key="ana_ek_baz",
            help="Ortalama stok: g·Ī  |  Maksimum stok: g·I_max (ek depo kapasitesi en yüksek stok düzeyine göre kiralanıyorsa).",
        )

    st.divider()
    stok_plani_olustur = st.button("Stok Planını Oluştur", type="primary", **genis(st.button))
    if stok_plani_olustur:
        st.session_state["hesaplandi"] = True
        for anahtar in list(st.session_state.keys()):
            if anahtar.startswith(("duy_", "egri_", "sim_")):
                del st.session_state[anahtar]


# ==========================================
# YARDIMCI FONKSİYONLAR
# ==========================================
def stok_grafigi_ciz(Q_opt, b_opt, T, t1, t2, model_adi):
    fig, ax = plt.subplots(figsize=(8, 3.8))

    I_max = Q_opt - b_opt
    if b_opt == 0:
        x = [0, 0, T, T, 2 * T]
        y = [0, Q_opt, 0, Q_opt, 0]
    else:
        x = [0, 0, t1, T, T, T + t1, 2 * T]
        y = [0, I_max, 0, -b_opt, I_max, 0, -b_opt]

    ax.plot(x, y, color=MAVI, linewidth=2.2, label="Stok Seviyesi")
    ax.axhline(0, color=LACIVERT, linewidth=1)
    ax.fill_between(x, y, 0, where=[val >= 0 for val in y], color=MAVI, alpha=0.15, label="Elde Bulunan Stok")
    if b_opt > 0:
        ax.fill_between(x, y, 0, where=[val <= 0 for val in y], color=KIRMIZI, alpha=0.22, label="Sonradan Karşılama (b)")

    ax.set_title(f"{model_adi} - Stok Seviyesi Grafiği (2 Çevrim)", color=LACIVERT, fontweight="bold", loc="left")
    ax.set_xlabel("Zaman (Yıl)", color=GRI)
    ax.set_ylabel("Stok Miktarı (Adet)", color=GRI)
    ax.grid(True, linestyle="--", alpha=0.35)
    for yon in ("top", "right"):
        ax.spines[yon].set_visible(False)
    for yon in ("left", "bottom"):
        ax.spines[yon].set_color("#B9C7D9")
    ax.tick_params(colors=GRI)
    ax.legend(loc="upper right", frameon=False)
    fig.tight_layout()
    return fig


def maliyet_dagilimi_ciz(satirlar):
    """satirlar: [(ad, tutar), ...] - toplam satırı hariç."""
    adlar = [s[0] for s in satirlar]
    tutarlar = [s[1] for s in satirlar]
    fig, ax = plt.subplots(figsize=(6, 3.0 + 0.2 * len(satirlar)))
    renkler = [MAVI, ACIK_MAVI, KIRMIZI, "#E0A458", "#6C8EAD", "#4A7C59", "#7A5C99"][: len(satirlar)]
    cubuklar = ax.barh(adlar[::-1], tutarlar[::-1], color=renkler[::-1])
    ax.bar_label(cubuklar, labels=[f"{t:,.2f}" for t in tutarlar[::-1]], padding=4, color=LACIVERT, fontsize=9)
    ax.set_xlabel(f"{pb} / Yıl", color=GRI)
    ax.set_title("Yıllık Maliyet Dağılımı", color=LACIVERT, fontweight="bold", loc="left")
    for yon in ("top", "right"):
        ax.spines[yon].set_visible(False)
    for yon in ("left", "bottom"):
        ax.spines[yon].set_color("#B9C7D9")
    ax.tick_params(colors=GRI)
    ax.set_xlim(0, max(tutarlar) * 1.25 if max(tutarlar) > 0 else 1)
    fig.tight_layout()
    return fig


def maliyet_tablosu(kalemler, toplam_adi, toplam):
    """kalemler: [(ad, tutar), ...]. Tutar ve yüzde sütunlarıyla tablo döndürür."""
    satirlar = []
    for ad, tutar in kalemler:
        oran = (tutar / toplam * 100) if toplam > 0 else 0.0
        satirlar.append([ad, f"{tutar:,.2f}", f"%{oran:.1f}"])
    satirlar.append([toplam_adi, f"{toplam:,.2f}", "%100.0"])
    return pd.DataFrame(satirlar, columns=["Maliyet Kalemi", f"Tutar ({pb}/Yıl)", "Pay"])


def bolum(baslik):
    st.markdown(f'<div class="bolum">{baslik}</div>', unsafe_allow_html=True)


# ==========================================
# RAPORLAMA FONKSİYONLARI
# ==========================================
def tr_say(x, nd=2, binlik=True):
    """Sayıyı Türkçe biçimde yazar (1.234,56). binlik=False ise Excel için binlik ayracı kullanılmaz."""
    s = f"{x:,.{nd}f}" if binlik else f"{x:.{nd}f}"
    return s.replace(",", "§").replace(".", ",").replace("§", ".")


def rapor_zamani():
    try:
        from zoneinfo import ZoneInfo

        return datetime.now(ZoneInfo("Europe/Istanbul"))
    except Exception:
        return datetime.now()


def _deger(v, binlik=True):
    if isinstance(v, str):
        return v
    if isinstance(v, int):  # Tam sayıya yuvarlanmış değerler (Q*, b*, Q*-b*) ondalıksız yazılır
        return tr_say(v, 0, binlik=binlik)
    return tr_say(v, binlik=binlik)


def rapor_girdileri():
    """Rapora yazılacak model bilgileri ve girdi parametreleri."""
    metinler = [("Seçilen Model", model_etiketi), ("Para Birimi", PARA_BIRIMLERI[pb][1])]
    metinler.append(
        ("Stokta Bulundurma Esası", "Ortalama stok (Ī) esaslı" if h_baz == BAZ_ORT else "Maksimum stok (I_max) esaslı")
    )
    ek = []
    if siparis_ek_var:
        ek.append("Sipariş maliyetine ek maliyet (nakliye vb.)")
    if depo_ek_var:
        ek.append(
            "Depolama maliyetine ek maliyet ("
            + ("ortalama stok" if ek_baz == BAZ_ORT else "maksimum stok")
            + " esaslı)"
        )
    metinler.append(("Ek Operasyonel Maliyetler", "; ".join(ek) if ek else "Uygulanmamıştır"))

    sayilar = [
        ("Yıllık Talep (D)", D, "adet/yıl"),
        ("Sipariş Verme Maliyeti (A)", A, f"{pb}/sipariş"),
    ]
    if "doğrudan" in h_durumu:
        sayilar.append(("Stokta Bulundurma Maliyeti (h)", h, f"{pb}/adet-yıl"))
        if C > 0:
            sayilar.append(("Birim Satın Alma Maliyeti (C)", C, f"{pb}/adet"))
    else:
        sayilar.append(("Birim Satın Alma Maliyeti (C)", C, f"{pb}/adet"))
        sayilar.append(("Stokta Bulundurma Maliyet Oranı (i)", i_yuzde, "%"))
        sayilar.append(("Stokta Bulundurma Maliyeti (h = i × C)", h, f"{pb}/adet-yıl"))
    if "Model 3" in sonradan_karsilama:
        sayilar.append(("Zamana Bağlı Sonradan Karşılama Maliyeti (π̂)", pi_hat, f"{pb}/adet-yıl"))
        if pi_var_mi:
            sayilar.append(("Zamandan Bağımsız Sonradan Karşılama Maliyeti (π)", pi_sabit, f"{pb}/adet"))
    if siparis_ek_var:
        sayilar.append(("Ek Sipariş Maliyeti (A_ek)", A_ek, f"{pb}/sipariş"))
    if depo_ek_var:
        sayilar.append(("Ek Depolama Maliyeti (g)", g_ek, f"{pb}/adet-yıl"))
    return metinler, sayilar


def rapor_notlari():
    yuvarlanan = "Q* ve b*" if "Model 3" in sonradan_karsilama else "Q*"
    notlar = [
        "Hesaplamalar yıl 365 gün esas alınarak yapılmıştır. Talebin sabit ve önceden bilindiği, "
        "siparişlerin verildiği anda teslim alındığı varsayılmıştır.",
        "Sunulan değerler, girilen parametreler altında toplam yıllık maliyeti en küçükleyen (optimum) "
        "stok politikasını göstermektedir.",
        f"{yuvarlanan} en yakın tam sayıya yuvarlanmıştır (ondalık kısım 0,5 ve üzeri ise yukarı, 0,5'ten "
        "küçük ise aşağı). Diğer tüm göstergeler ve maliyetler yuvarlanmış değerler üzerinden hesaplanmıştır.",
    ]
    if "Model 3" in sonradan_karsilama:
        notlar.append(
            "Sonradan karşılama (yoksatma) politikası uygulanmıştır; stok tükendiğinde gelen talep "
            "bekletilmekte ve bir sonraki teslimatta karşılanmaktadır."
        )
    if h_baz == BAZ_MAKS:
        notlar.append(
            "Stokta bulundurma maliyeti (h), maksimum stok düzeyi (I_max) üzerinden hesaplanmıştır; "
            "optimum sipariş miktarı bu esasa göre yeniden türetilmiştir."
        )
    if siparis_ek_var:
        notlar.append(
            "Ek sipariş maliyeti (A_ek), her sipariş için oluştuğundan yıllık maliyete (D/Q)·A_ek olarak yansıtılmıştır."
        )
    if depo_ek_var:
        if ek_baz == BAZ_ORT:
            notlar.append("Ek depolama maliyeti (g), ortalama stok düzeyi (Ī) üzerinden hesaplanmıştır.")
        else:
            notlar.append(
                "Ek depolama maliyeti (g), maksimum stok düzeyi (I_max) üzerinden hesaplanmıştır; "
                "optimum sipariş miktarı bu esasa göre yeniden türetilmiştir."
            )
    notlar.append(
        "Bu rapor karar destek amacıyla otomatik olarak üretilmiştir. Uygulamaya geçmeden önce "
        "girdi parametrelerinin güncelliği ve doğruluğu teyit edilmelidir."
    )
    return notlar


def _paylar(kalemler, toplam):
    return [(ad, tutar, (tutar / toplam * 100) if toplam > 0 else 0.0) for ad, tutar in kalemler]


def rapor_metni(sonuclar, ozet, kalemler, toplam_adi, toplam, tarih, rapor_no):
    G = 80
    kalin, ince = "=" * G, "-" * G
    metinler, sayilar = rapor_girdileri()

    def satir(ad, deger, birim=""):
        return f" {ad:<52}{(_deger(deger) + ' ' + birim).strip():>26}"

    L = [
        kalin,
        "PERAKENDECİ STOK MODELLERİ BİLGİ SİSTEMİ".center(G),
        "STOK POLİTİKASI VE MALİYET ANALİZİ RAPORU".center(G),
        kalin,
        f" Rapor No            : {rapor_no}",
        f" Düzenlenme Tarihi   : {tarih:%d.%m.%Y %H:%M}",
        " Düzenleyen          : Perakendeci Stok Modelleri Bilgi Sistemi",
        "",
        "1. MODEL VE GİRDİ PARAMETRELERİ",
        ince,
    ]
    for ad, v in metinler:
        L.append(
            textwrap.fill(
                f"{ad:<26}: {v}", width=G - 1, initial_indent=" ", subsequent_indent=" " + " " * 28
            )
        )
    L.append("")
    L += [satir(ad, v, b) for ad, v, b in sayilar]
    L += ["", "2. OPTİMUM SONUÇLAR", ince]
    L += [satir(ad, v, b) for ad, v, b in sonuclar]
    L += ["", "3. KARAR ÖZETİ", ince]
    L.append(textwrap.fill(ozet, width=G - 2, initial_indent=" ", subsequent_indent=" "))
    L += ["", "4. YILLIK MALİYET ANALİZİ", ince]
    tutar_basligi = f"Tutar ({pb}/Yıl)"
    L.append(f" {'Maliyet Kalemi':<55}{tutar_basligi:>15}{'Pay':>8}")
    L.append(" " + "-" * (G - 2))
    for ad, tutar, pay in _paylar(kalemler, toplam):
        L.append(f" {ad:<55}{tr_say(tutar):>15}{('%' + tr_say(pay, 1)):>8}")
    L.append(" " + "-" * (G - 2))
    L.append(f" {toplam_adi:<55}{tr_say(toplam):>15}{'%100,0':>8}")
    L += ["", "5. DEĞERLENDİRME VE NOTLAR", ince]
    for i, n in enumerate(rapor_notlari(), 1):
        L.append(textwrap.fill(n, width=G - 2, initial_indent=f" {i}. ", subsequent_indent="    "))
    L += [
        "",
        kalin,
        "Bu rapor Perakendeci Stok Modelleri Bilgi Sistemi tarafından otomatik olarak".center(G),
        "üretilmiştir.".center(G),
        kalin,
    ]
    return "\n".join(L).replace("\n", "\r\n") + "\r\n"


def rapor_csv(sonuclar, ozet, kalemler, toplam_adi, toplam, tarih, rapor_no):
    """Excel (Türkçe) uyumlu: ';' ayraçlı, ondalık virgüllü. UTF-8 BOM ile kodlanmalıdır."""
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";", lineterminator="\r\n")
    metinler, sayilar = rapor_girdileri()

    w.writerow(["PERAKENDECİ STOK MODELLERİ BİLGİ SİSTEMİ"])
    w.writerow(["Stok Politikası ve Maliyet Analizi Raporu"])
    w.writerow(["Rapor No", rapor_no])
    w.writerow(["Düzenlenme Tarihi", f"{tarih:%d.%m.%Y %H:%M}"])
    w.writerow([])
    w.writerow(["1. MODEL VE GİRDİ PARAMETRELERİ"])
    w.writerow(["Parametre", "Değer", "Birim"])
    for ad, v in metinler:
        w.writerow([ad, v, ""])
    for ad, v, b in sayilar:
        w.writerow([ad, _deger(v, binlik=False), b])
    w.writerow([])
    w.writerow(["2. OPTİMUM SONUÇLAR"])
    w.writerow(["Gösterge", "Değer", "Birim"])
    for ad, v, b in sonuclar:
        w.writerow([ad, _deger(v, binlik=False), b])
    w.writerow([])
    w.writerow(["3. KARAR ÖZETİ"])
    w.writerow([ozet])
    w.writerow([])
    w.writerow(["4. YILLIK MALİYET ANALİZİ"])
    w.writerow(["Maliyet Kalemi", f"Tutar ({pb}/Yıl)", "Pay (%)"])
    for ad, tutar, pay in _paylar(kalemler, toplam):
        w.writerow([ad, tr_say(tutar, binlik=False), tr_say(pay, 1, binlik=False)])
    w.writerow([toplam_adi, tr_say(toplam, binlik=False), "100,0"])
    w.writerow([])
    w.writerow(["5. DEĞERLENDİRME VE NOTLAR"])
    for i, n in enumerate(rapor_notlari(), 1):
        w.writerow([f"{i}. {n}"])
    return buf.getvalue()


# ==========================================
# ANA ALAN: SEKMELER
# ==========================================
model_etiketi = (
    "Model 4 · Klasik EOQ (Yoksatmasız)"
    if "Model 4" in sonradan_karsilama
    else ("Model 3 · Perakendeci Modeli (π > 0)" if pi_var_mi else "Model 3 · Perakendeci Modeli (π = 0)")
)
ek_ozet = []
if siparis_ek_var:
    ek_ozet.append("Sipariş")
if depo_ek_var:
    ek_ozet.append("Depolama (" + ("ortalama stok" if ek_baz == BAZ_ORT else "maksimum stok") + ")")
rozet_metni = f"Seçili model: {model_etiketi} · Para birimi: {pb}"
if ek_ozet:
    rozet_metni += " · Ek maliyet: " + ", ".join(ek_ozet)
st.markdown(f'<span class="rozet">{rozet_metni}</span>', unsafe_allow_html=True)


def formuller_uret():
    """Seçili modele, stokta bulundurma esasına ve ek maliyet tercihlerine göre LaTeX formüllerini üretir."""
    A_s = r"(A + A_{ek})" if siparis_ek_var else "A"
    maks = depo_ek_var and ek_baz == BAZ_MAKS
    h_maks = h_baz == BAZ_MAKS

    if "Model 4" in sonradan_karsilama:
        baslik = "*Model 4 - Klasik EOQ (sonradan karşılama yok)*"
        h_s = "2h" if h_maks else "h"
        H = h_s if not depo_ek_var else (f"({h_s}+2g)" if maks else f"({h_s}+g)")
        q = r"Q^* = \sqrt{\dfrac{2@A@D}{@H@}}".replace("@A@", A_s).replace("@H@", H)
        k = (r"K(Q) = \dfrac{D}{Q}@A@ + Q\,h" if h_maks else r"K(Q) = \dfrac{D}{Q}@A@ + \dfrac{Q}{2}h").replace("@A@", A_s)
        if depo_ek_var:
            k += r" + Q\,g" if maks else r" + \dfrac{Q}{2}g"
        k += " + DC"
        return baslik, [q, k]

    baslik = "*Model 3 - Perakendeci Modeli (π > 0)" if pi_var_mi else "Model 3 - Perakendeci Modeli (π = 0)*"
    if h_maks:
        # h maksimum stok üzerinden: alfa = Ī esaslı, beta = I_max esaslı maliyetler (bkz. model3_coz)
        alfa = "g" if depo_ek_var and not maks else ""
        beta = "(h+g)" if maks else "h"
        toplam = "(h+g)" if depo_ek_var else "h"
        pay = (r"2@A@D(g+\hat{\pi})" if alfa else r"2@A@D\hat{\pi}") + (r" - (\pi D)^2" if pi_var_mi else "")
        payda = r"\hat{\pi}(g+2h) - h^2" if alfa else beta + r"(2\hat{\pi} - " + beta + ")"
        q = r"Q^* = \sqrt{\dfrac{" + pay + "}{" + payda + "}}"
        b = (
            r"b^* = \dfrac{" + toplam + "Q^*" + (r" - \pi D" if pi_var_mi else "") + "}{"
            + (r"g+\hat{\pi}" if alfa else r"\hat{\pi}") + "}"
        )
        H = "h"  # aşağıdaki ortak satırlar için (bu dalda @H@ kullanılmaz)
    elif not maks:
        H = "(h+g)" if depo_ek_var else "h"
        if pi_var_mi:
            q = r"Q^* = \sqrt{\left(\dfrac{2@A@D}{@H@} - \dfrac{(\pi D)^2}{@H@(@H@+\hat{\pi})}\right)\dfrac{@H@+\hat{\pi}}{\hat{\pi}}}"
            b = r"b^* = \dfrac{@H@Q^* - \pi D}{@H@+\hat{\pi}}"
        else:
            q = r"Q^* = \sqrt{\dfrac{2@A@D}{@H@}\cdot\dfrac{@H@+\hat{\pi}}{\hat{\pi}}}"
            b = r"b^* = Q^*\,\dfrac{@H@}{@H@+\hat{\pi}}"
    else:
        if pi_var_mi:
            q = r"Q^* = \sqrt{\dfrac{2@A@D(h+\hat{\pi}) - (\pi D)^2}{\hat{\pi}(h+2g) - g^2}}"
            b = r"b^* = \dfrac{(h+g)Q^* - \pi D}{h+\hat{\pi}}"
        else:
            q = r"Q^* = \sqrt{\dfrac{2@A@D(h+\hat{\pi})}{\hat{\pi}(h+2g) - g^2}}"
            b = r"b^* = \dfrac{(h+g)Q^*}{h+\hat{\pi}}"
    q = q.replace("@A@", A_s).replace("@H@", H if not maks else "h")
    b = b.replace("@H@", H if not maks else "h")

    h_terimi = r"(Q-b)\,h" if h_maks else r"\dfrac{(Q-b)^2}{2Q}h"
    k = (r"K(Q,b) = \dfrac{D}{Q}@A@ + " + h_terimi + r" + \dfrac{b^2}{2Q}\hat{\pi}").replace("@A@", A_s)
    if pi_var_mi:
        k += r" + \dfrac{D}{Q}\pi b"
    if depo_ek_var:
        k += r" + (Q-b)\,g" if maks else r" + \dfrac{(Q-b)^2}{2Q}g"
    k += " + DC"
    return baslik, [q, b, k]


sekme_sonuc, sekme_formul = st.tabs(["Sonuçlar", "Model Formülleri"])

# ------------------------------------------
# SEKME: MODEL FORMÜLLERİ
# ------------------------------------------
with sekme_formul:
    with st.expander("Model seçim karar ağacı", expanded=False):
        st.markdown("**Stok tükenince talep bekletiliyor mu?**")
        st.markdown(("**→ Model 4 (Klasik EOQ) — seçili**" if "Model 4" in sonradan_karsilama else "→ Model 4 (Klasik EOQ)") + " · Hayır")
        st.markdown(("**→ Model 3 — seçili**" if "Model 3" in sonradan_karsilama else "→ Model 3") + " · Evet")
        st.markdown("&nbsp;&nbsp;&nbsp;&nbsp; ↳ Yalnızca zamana bağlı yoksatma: π = 0  \n&nbsp;&nbsp;&nbsp;&nbsp; ↳ İki tür yoksatma maliyeti: π > 0", unsafe_allow_html=True)
        st.caption(f"Mevcut seçim: {model_etiketi}")
    formul_baslik, formul_listesi = formuller_uret()
    st.markdown(formul_baslik)
    for formul in formul_listesi:
        st.latex(formul)

    st.caption(
        "Simgeler: D yıllık talep, A sipariş maliyeti, A_ek ek sipariş maliyeti, h stokta bulundurma maliyeti, "
        "g ek depolama maliyeti, C birim satın alma maliyeti, π̂ zamana bağlı sonradan karşılama maliyeti, "
        "π zamandan bağımsız sonradan karşılama maliyeti, Ī ortalama stok, I_max maksimum stok."
    )
    if depo_ek_var and ek_baz == BAZ_MAKS:
        st.caption(
            "Ek depolama maliyeti maksimum stok düzeyi üzerinden hesaplandığında, maliyet fonksiyonunun Q ve b'ye göre "
            "türevleri sıfıra eşitlenerek yukarıdaki Q* ve b* ifadeleri elde edilir."
        )
    if h_baz == BAZ_MAKS:
        st.caption(
            "Stokta bulundurma maliyeti maksimum stok düzeyi üzerinden hesaplandığında maliyet fonksiyonunda h·Ī yerine "
            "h·I_max terimi yer alır; yukarıdaki ifadeler bu fonksiyonun türevleri sıfıra eşitlenerek elde edilir."
        )

# ------------------------------------------
# SEKME: SONUÇLAR
# ------------------------------------------
with sekme_sonuc:
    if not st.session_state.get("hesaplandi", False):
        st.markdown(
            """
            <div class="bos-durum">
                <b>Henüz hesaplama yapılmadı.</b><br>
                Sol menüden modeli seçip parametreleri girin, ardından
                <b>Stok Planını Oluştur</b> düğmesine basın.
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.stop()


# ==========================================
# İNTERAKTİF ANALİZLER (mevcut optimizasyon fonksiyonlarını kullanır)
# ==========================================
def analiz_girdileri():
    m3 = "Model 3" in sonradan_karsilama
    return dict(model=3 if m3 else 4, D=D, A=A, h=h, C=C, A_ek=A_ek,
                g=g_ek, h_baz=h_baz, ek_baz=ek_baz, pb=pb,
                pi_hat=pi_hat if m3 else 0.0, pi=pi_sabit if m3 else 0.0,
                oranli="doğrudan" not in h_durumu,
                i=i_yuzde if "doğrudan" not in h_durumu else None,
                pi_var=pi_var_mi, sip_ek=siparis_ek_var, depo_ek=depo_ek_var)


def politika_maliyeti(p, Q, b=0):
    """Yıllık maliyet bileşenleri; NumPy dizileriyle de çalışır."""
    I_max = Q - b
    I_ort = I_max ** 2 / (2 * Q)
    sip = p['D'] / Q * (p['A'] + p['A_ek'])
    stok = p['h'] * (I_ort if p['h_baz'] == BAZ_ORT else I_max)
    depo = p['g'] * (I_ort if p['ek_baz'] == BAZ_ORT else I_max)
    yok = p['pi_hat'] * b ** 2 / (2 * Q) + p['pi'] * p['D'] * b / Q if p['model'] == 3 else 0
    alim = p['D'] * p['C']
    return dict(siparis=sip, stok=stok, depo=depo, yoksatma=yok, satin_alma=alim,
                toplam=sip + stok + depo + yok + alim)


def analiz_coz(p):
    """Ana sonuç ekranındaki model ve yuvarlama kurallarını izler."""
    a = p['A'] + p['A_ek']
    if p['model'] == 4:
        q = model4_coz(p['D'], a, p['h'], p['g'], p['ek_baz'], p['h_baz'])
        b = 0.0
    else:
        q, b, hata = model3_coz(p['D'], a, p['h'], p['g'], p['ek_baz'], p['pi_hat'], p['pi'], p['h_baz'])
        if hata:
            return dict(hata=hata)
        if b <= 0:
            return dict(hata='b_negatif')
    Q = max(1, tam_sayiya_yuvarla(q))
    B = tam_sayiya_yuvarla(b)
    return dict(Q=Q, b=B, q=q, b_surekli=b, I_max=Q-B, I_ort=(Q-B)**2/(2*Q),
                T=365*Q/p['D'], toplam=politika_maliyeti(p,Q,B)['toplam'])


ANALIZ_HATALARI = {'ekonomik_degil':'Bu parametrelerde iç çözüm ekonomik değil.',
                   'stok_yok':'İç çözümde pozitif stok bulunmuyor.',
                   'b_negatif':'İç çözümde b* ≤ 0; Model 4 değerlendirilmeli.'}


def plot_goster(fig, key):
    fig.update_layout(template='plotly_white', font=dict(color=LACIVERT),
                      margin=dict(l=20,r=20,t=45,b=30), legend=dict(orientation='h', y=1.1))
    st.plotly_chart(fig, key=key, **genis(st.plotly_chart))


def senaryo_kaydet(ad, p, r):
    if 'hata' in r:
        return
    liste = st.session_state.setdefault('stok_senaryolari', [])
    liste.append(dict(ad=ad.strip() or f'Senaryo {len(liste)+1}', p=dict(p), r=dict(r)))
    # Oturumda son 30 kayıt tutulur.
    st.session_state['stok_senaryolari'] = liste[-30:]


def analiz_parametreleri(p):
    sozluk = {'D':'Yıllık talep (D)', 'A':'Sipariş maliyeti (A)'}
    if p['oranli']:
        sozluk.update({'i':'Stok maliyet oranı (i)', 'C':'Birim satın alma maliyeti (C)'})
    else:
        sozluk['h'] = 'Stokta bulundurma maliyeti (h)'
        sozluk['C'] = 'Birim satın alma maliyeti (C)'
    if p['sip_ek']: sozluk['A_ek'] = 'Ek sipariş maliyeti (A_ek)'
    if p['depo_ek']: sozluk['g'] = 'Ek depolama maliyeti (g)'
    if p['model']==3:
        sozluk['pi_hat'] = 'Zamana bağlı yoksatma (π̂)'
        if p['pi_var']: sozluk['pi'] = 'Zamandan bağımsız yoksatma (π)'
    return sozluk


def parametre_degistir(p, degisim):
    yeni = dict(p, **degisim)
    if yeni['oranli']:
        yeni['h'] = yeni['i'] * yeni['C'] / 100
    return yeni


def duyarlilik_goster(p, r):
    st.markdown('#### What-if analizi')
    st.caption('Kaydırma çubukları ana girdileri değiştirmez; yalnızca bu analizde yeni bir senaryo oluşturur.')
    alanlar = analiz_parametreleri(p)
    farklar = {}
    kolonlar = st.columns(2)
    for n,(k,etiket) in enumerate(alanlar.items()):
        with kolonlar[n%2]:
            if p[k] == 0:
                # Yüzde değişimi sıfırdan farklı bir değer üretemez.
                farklar[k] = st.number_input(etiket + ' (yeni değer)', min_value=0.0, value=0.0, key='duy_sifir_'+k)
            else:
                yuzde = st.slider(etiket + f' · başlangıç {p[k]:.4g}', -90, 200, 0, 5, key='duy_'+k)
                farklar[k] = p[k]*(1+yuzde/100)
                st.caption(f'Yeni değer: {farklar[k]:,.4g}')
    yeni = parametre_degistir(p, farklar)
    if yeni['oranli'] and yeni['i'] > 1000:
        st.warning('Yeni i oranı ana giriş ekranındaki %1000 sınırını aşıyor; oranı azaltın.')
        sonuc = {'hata':'oran_sinir'}
    else:
        sonuc = analiz_coz(yeni)
    if 'hata' in sonuc:
        st.warning(ANALIZ_HATALARI.get(sonuc['hata'],'Geçerli aralığın dışında.'))
    else:
        c1,c2,c3 = st.columns(3)
        c1.metric('Yeni Q*',f"{sonuc['Q']} adet",f"{sonuc['Q']-r['Q']:+d} adet")
        c2.metric('Yeni b*',f"{sonuc['b']} adet",f"{sonuc['b']-r['b']:+d} adet",delta_color='off')
        c3.metric('Yeni yıllık maliyet',f"{sonuc['toplam']:,.2f} {p['pb']}",f"{sonuc['toplam']-r['toplam']:+,.2f} {p['pb']}",delta_color='inverse')
        st.caption(f"Yeni çevrim: {sonuc['T']:.2f} gün · Yeni ortalama stok: {sonuc['I_ort']:.2f} adet · h = {yeni['h']:.4g}")
        if st.button('What-if sonucunu senaryolara kaydet',key='duy_kaydet'):
            senaryo_kaydet('What-if',yeni,sonuc)
            st.success('Senaryo kaydedildi.')
    st.divider()
    st.markdown('#### Tek parametre duyarlılık eğrisi')
    k = st.selectbox('İncelenecek parametre',list(alanlar),format_func=alanlar.get,key='duy_tek')
    if p[k] == 0:
        st.info('Başlangıç değeri sıfır olduğu için yüzdesel analiz uygulanamaz; yukarıdaki yeni değer alanını kullanın.')
        return
    satir = []
    for deg in range(-50, 51, 5):
        pp = parametre_degistir(p,{k:p[k]*(1+deg/100)})
        rr = analiz_coz(pp) if not (pp['oranli'] and pp['i']>1000) else {'hata':'oran_sinir'}
        satir.append({'Değişim (%)':deg,'Q*':rr.get('Q'), 'b*':rr.get('b'), 'Maliyet':rr.get('toplam')})
    df = pd.DataFrame(satir)
    metrik = st.selectbox('Grafikte gösterilecek sonuç',['Q*','b*','Maliyet'] if p['model']==3 else ['Q*','Maliyet'],key='duy_metrik')
    fig = go.Figure(go.Scatter(x=df['Değişim (%)'],y=df[metrik],mode='lines+markers',line=dict(color=MAVI),connectgaps=False))
    fig.update_layout(xaxis_title='Parametre değişimi (%)',yaxis_title=metrik + (f" ({p['pb']}/yıl)" if metrik=='Maliyet' else ' (adet)'))
    plot_goster(fig,'duy_grafik')
    st.dataframe(df[df['Değişim (%)'].isin([-30,-20,-10,0,10,20,30])],hide_index=True,**genis(st.dataframe))
    st.caption('Boş değerler, ilgili parametre değişiminde ana modelin geçerli iç çözüm üretmediğini gösterir.')


def maliyet_egrisi_goster(p,r):
    st.markdown('#### Alternatif sipariş politikası')
    st.caption('Q ve (Model 3 için) b değerlerini değiştirerek yıllık maliyetin nasıl değiştiğini inceleyin.')
    dahil = st.checkbox('Satın alma maliyetini grafik ve karşılaştırmaya dahil et',value=False,key='egri_dc')
    # Sipariş miktarı için mutlak sınır yerine referansa göre oran kullanılır.
    yuzde = st.slider('Sipariş miktarı, Q* değerinin yüzdesi (%)',10,300,100,1,key='egri_q')
    Q = max(1,tam_sayiya_yuvarla(r['Q']*yuzde/100))
    if p['model']==3:
        b_oran = st.slider('Yoksatma miktarı (Q içindeki pay, %)',0.0,100.0,float(100*r['b']/r['Q']),0.01,key='egri_b')
        b = min(Q,max(0,tam_sayiya_yuvarla(Q*b_oran/100)))
    else:
        b = 0
    maliyet = politika_maliyeti(p,Q,b)
    dc = 0 if dahil else maliyet['satin_alma']
    secilen = maliyet['toplam']-dc
    referans = r['toplam']-dc
    c1,c2,c3=st.columns(3)
    c1.metric('Seçilen Q / b' if p['model']==3 else 'Seçilen Q',f'{Q} / {b}' if p['model']==3 else f'{Q} adet')
    c2.metric('Yıllık maliyet',f"{secilen:,.2f} {p['pb']}")
    c3.metric('Ana sonuçtan fark',f"{secilen-referans:+,.2f} {p['pb']}",f'{(secilen/referans-1)*100:+.2f}%',delta_color='inverse')
    if secilen < referans-1e-7:
        st.info('Seçilen tam sayı politikası, ana ekrandaki yuvarlanmış Q* ve b* değerlerinden daha düşük maliyetli. Analitik çözüm sürekli değişkenler için türetilmiştir.')
    qs=np.linspace(max(.01,min(r['Q']*.15,Q*.9)),max(r['Q']*3,Q*1.05),200)
    if p['model']==3:
        # Her Q için maliyeti en küçükleyen b (0 ≤ b ≤ Q) kullanılır.
        alfa=(p['h'] if p['h_baz']==BAZ_ORT else 0)+(p['g'] if p['ek_baz']==BAZ_ORT else 0)
        beta=(p['h'] if p['h_baz']==BAZ_MAKS else 0)+(p['g'] if p['ek_baz']==BAZ_MAKS else 0)
        bs=np.clip(((alfa+beta)*qs-p['pi']*p['D'])/(alfa+p['pi_hat']),0,qs)
        st.caption('2B eğride her Q için en düşük maliyetli sürekli b kullanılır; seçilen nokta kendi b değerini gösterir.')
    else:
        bs=0
    m=politika_maliyeti(p,qs,bs)
    fig=go.Figure()
    for ad,y,renk in [('Sipariş',m['siparis'],ACIK_MAVI),('Stok ve ek depo',m['stok']+m['depo'],'#4A7C59'),('Toplam',m['toplam']-dc,MAVI)]:
        fig.add_scatter(x=qs,y=y,mode='lines',name=ad,line=dict(color=renk,width=3 if ad=='Toplam' else 2))
    if p['model']==3: fig.add_scatter(x=qs,y=m['yoksatma'],name='Yoksatma',mode='lines',line=dict(color=KIRMIZI))
    fig.add_scatter(x=[r['Q']],y=[referans],name='Ana sonuç',mode='markers',marker=dict(size=11,color='#4A7C59'))
    fig.add_scatter(x=[Q],y=[secilen],name='Seçilen politika',mode='markers',marker=dict(size=12,color=KIRMIZI,symbol='diamond'))
    fig.update_layout(xaxis_title='Sipariş miktarı (adet)',yaxis_title=f"Maliyet ({p['pb']}/yıl)",hovermode='closest')
    plot_goster(fig,'maliyet_egri')
    if p['model']==3:
        with st.expander('3 boyutlu maliyet yüzeyi (Q ve b)',expanded=False):
            q_grid=np.linspace(max(.01,r['Q']*.2),max(r['Q']*2.5,Q),45)
            b_grid=np.linspace(0,max(r['Q']*2.5,Q),45)
            Qg,Bg=np.meshgrid(q_grid,b_grid)
            z=np.where(Bg<=Qg,politika_maliyeti(p,Qg,Bg)['toplam']-dc,np.nan)
            fig3=go.Figure(go.Surface(x=Qg,y=Bg,z=z,colorscale='Blues',colorbar=dict(title=p['pb']),name='Maliyet'))
            fig3.add_trace(go.Scatter3d(x=[r['Q'],Q],y=[r['b'],b],z=[referans,secilen],mode='markers',marker=dict(size=5,color=['#4A7C59',KIRMIZI]),text=['Ana sonuç','Seçilen politika'],name='Politikalar'))
            fig3.update_layout(scene=dict(xaxis_title='Q',yaxis_title='b',zaxis_title=f"{p['pb']}/yıl"),height=500)
            plot_goster(fig3,'maliyet_3b')
    if st.button('Seçilen politikayı senaryolara kaydet',key='egri_kaydet'):
        rr=dict(r,Q=Q,b=b,I_max=Q-b,I_ort=(Q-b)**2/(2*Q),T=365*Q/p['D'],toplam=maliyet['toplam'])
        senaryo_kaydet('Manuel politika',p,rr)
        st.success('Senaryo kaydedildi.')


def stok_simulasyon_fig(p,r,cevrim=2,hiz=120):
    Q,b,T=r['Q'],r['b'],r['T']
    I=Q-b
    t1=T*I/Q
    x,y=[],[]
    for j in range(cevrim):
        x.extend([j*T,j*T+t1,(j+1)*T,(j+1)*T]); y.extend([I,0,-b,I])
    fig=go.Figure()
    # Pozitif ve negatif bölgeler ayrı gölgelendirilir.
    fig.add_scatter(x=x,y=[max(0,v) for v in y],fill='tozeroy',mode='lines',line=dict(width=0),fillcolor='rgba(31,78,121,0.14)',name='Eldeki stok',hoverinfo='skip')
    fig.add_scatter(x=x,y=[min(0,v) for v in y],fill='tozeroy',mode='lines',line=dict(width=0),fillcolor='rgba(178,58,72,0.16)',name='Bekleyen talep',hoverinfo='skip')
    fig.add_scatter(x=x,y=y,mode='lines',line=dict(color=MAVI,width=2.5),name='Net stok',hovertemplate='%{x:.2f} gün · %{y:.2f} adet<extra></extra>')
    def nokta(gun, net):
        return go.Scatter(x=[gun],y=[net],mode='markers+text',marker=dict(size=12,color=MAVI if net>=0 else KIRMIZI),text=[f'Stok: {max(0,net):.1f} | Bekleyen: {max(0,-net):.1f}'],textposition='top center',hovertemplate='Gün %{x:.2f}<br>Net stok %{y:.2f}<extra></extra>',showlegend=False)
    fig.add_trace(nokta(0,I))
    anlar=[]
    for j in range(cevrim):
        for f in sorted(set([i/40 for i in range(41)]+[I/Q])):
            anlar.append((j*T+f*T,I-f*Q))
        anlar.append(((j+1)*T,I)) # teslimat sonrası ayrı kare
    fig.frames=[go.Frame(name=str(i),data=[nokta(gun,net)],traces=[3]) for i,(gun,net) in enumerate(anlar)]
    opts=dict(frame=dict(duration=hiz,redraw=False),transition=dict(duration=0),fromcurrent=True,mode='immediate')
    steps=[dict(method='animate',args=[[str(i)],dict(mode='immediate',frame=dict(duration=0,redraw=False),transition=dict(duration=0))],label=f'{gun:.1f}') for i,(gun,net) in enumerate(anlar)]
    fig.update_layout(height=440,xaxis=dict(title='Zaman (gün)',range=[-T*.03,T*cevrim*1.03]),yaxis=dict(title='Net stok (adet)',range=[-b-max(Q*.15,1),I+max(Q*.3,1)],zeroline=True),
        updatemenus=[dict(type='buttons',direction='left',x=0,y=-.25,xanchor='left',buttons=[dict(label='▶ Başlat',method='animate',args=[None,opts]),dict(label='Ⅱ Duraklat',method='animate',args=[[None],dict(mode='immediate',frame=dict(duration=0,redraw=False),transition=dict(duration=0))]),dict(label='↺ Baştan',method='animate',args=[['0'],dict(mode='immediate',frame=dict(duration=0,redraw=False),transition=dict(duration=0))])])],
        sliders=[dict(active=0,steps=steps,currentvalue=dict(prefix='Gün: '),pad=dict(t=30),len=1,x=0,y=0)],margin=dict(b=110))
    return fig


def stok_simulasyon_goster(p,r):
    st.markdown('#### İnteraktif stok simülasyonu')
    c1,c2=st.columns(2)
    cevrim=c1.selectbox('Gösterilecek çevrim sayısı',[1,2,3],index=1,key='sim_cevrim')
    hiz=c2.selectbox('Animasyon hızı',['Yavaş','Normal','Hızlı'],index=1,key='sim_hiz')
    fig=stok_simulasyon_fig(p,r,cevrim,{'Yavaş':250,'Normal':120,'Hızlı':50}[hiz])
    fig.update_layout(template='plotly_white',font=dict(color=LACIVERT))
    st.plotly_chart(fig,key='sim_fig',**genis(st.plotly_chart))
    st.caption('Başlat/duraklat düğmeleri ve gün kaydırıcısı ile stok hareketini izleyin. Negatif net stok bekleyen talebi gösterir. Teslimat aynı anda gerçekleştiğinden çevrim sınırında dikey sıçrama vardır.')
    st.markdown('#### Sipariş takvimi')
    baslangic=st.date_input('İlk teslimat / sipariş tarihi',value=datetime.today().date(),key='takvim_baslangic')
    ufuk=365
    adet=max(1,math.ceil(ufuk/r['T']))
    limit=min(adet,2000)
    satir=[]
    for j in range(limit):
        gun=j*r['T']
        if gun>=ufuk: break
        tarih=datetime.combine(baslangic,datetime.min.time())+timedelta(days=gun)
        satir.append({'Sipariş':j+1,'Gün':round(gun,4),'Tarih / saat':tarih.strftime('%d.%m.%Y %H:%M'),'Miktar':r['Q']})
    df=pd.DataFrame(satir)
    st.dataframe(df,hide_index=True,**genis(st.dataframe))
    st.caption('365 günlük teorik plan; teslimat süresi sıfırdır. Gün kesirleri saat olarak gösterilir; ilk 2.000 siparişle sınırlıdır.')
    st.download_button('Sipariş takvimini indir (.csv)',df.to_csv(index=False,sep=';',decimal=',').encode('utf-8-sig'),'siparis_takvimi.csv','text/csv',key='takvim_indir')


def senaryolar_goster(p,r):
    st.markdown('#### Senaryo karşılaştırması ve geçmişi')
    st.caption('Kayıtlar tarayıcı oturumunda tutulur. Ana sonucu, what-if sonuçlarını ve manuel politikaları karşılaştırabilirsiniz.')
    ad=st.text_input('Senaryo adı',value='',placeholder='Örn. Mevcut politika',key='senaryo_ad')
    if st.button('Ana sonucu kaydet',key='senaryo_ana'):
        senaryo_kaydet(ad,p,r)
        st.success('Ana sonuç kaydedildi.')
    if st.button('Ortalama / maksimum stok esasını karşılaştır',key='senaryo_baz'):
        for baz in (BAZ_ORT,BAZ_MAKS):
            pp=dict(p,h_baz=baz); rr=analiz_coz(pp)
            if 'hata' in rr: st.warning(baz+': '+ANALIZ_HATALARI[rr['hata']])
            else: senaryo_kaydet('h: '+baz,pp,rr)
    if st.button('Model 3 / Model 4 karşılaştır',key='senaryo_model'):
        if p['model']==4:
            st.warning('Model 3 karşılaştırması için önce yan menüden Model 3 ve yoksatma maliyetlerini girin. Model 4 için bilinmeyen π̂ ve π varsayılmadı.')
        else:
            senaryo_kaydet('Model 3',p,r)
            pp=dict(p,model=4,pi_hat=0.,pi=0.,pi_var=False)
            senaryo_kaydet('Model 4',pp,analiz_coz(pp))
    if st.button('Ek maliyetli / ek maliyetsiz karşılaştır',key='senaryo_ek'):
        senaryo_kaydet('Mevcut ek maliyetler',p,r)
        pp=dict(p,A_ek=0.,g=0.,sip_ek=False,depo_ek=False)
        rr=analiz_coz(pp)
        if 'hata' in rr: st.warning(ANALIZ_HATALARI[rr['hata']])
        else: senaryo_kaydet('Ek maliyetsiz',pp,rr)
    st.button('Tüm senaryo geçmişini temizle',key='senaryo_temizle',on_click=lambda: st.session_state.update({'stok_senaryolari': []}))
    liste=st.session_state.get('stok_senaryolari',[])
    if not liste:
        st.info('Henüz senaryo kaydedilmedi.')
        return
    satir=[]
    for j,s in enumerate(liste,1):
        pp,rr=s['p'],s['r']
        satir.append({'Senaryo':f"{j}. {s['ad']}",'Model':pp['model'],'Para birimi':pp['pb'],'D':pp['D'],'A':pp['A'],'h':pp['h'],'C':pp['C'],'h esası':'Ortalama' if pp['h_baz']==BAZ_ORT else 'Maksimum','A_ek':pp['A_ek'],'g':pp['g'],'g esası':'Ortalama' if pp['ek_baz']==BAZ_ORT else 'Maksimum','π̂':pp['pi_hat'],'π':pp['pi'],'Q':rr['Q'],'b':rr['b'],'Ortalama stok':rr['I_ort'],'Çevrim (gün)':rr['T'],'Yıllık maliyet':rr['toplam']})
    df=pd.DataFrame(satir)
    st.dataframe(df,hide_index=True,**genis(st.dataframe))
    para=st.selectbox('Maliyet karşılaştırmasının para birimi',list(dict.fromkeys(df['Para birimi'])),key='senaryo_pb')
    gdf=df[df['Para birimi']==para]
    fig=go.Figure(go.Bar(x=gdf['Senaryo'],y=gdf['Yıllık maliyet'],marker_color=MAVI))
    fig.update_layout(yaxis_title=f'{para}/yıl',xaxis_title='Senaryo')
    plot_goster(fig,'senaryo_fig')
    st.caption('Farklı para birimleri aynı grafikte karşılaştırılmaz. Maliyet esasları gerçek işletme koşullarını temsil etmelidir. Manuel politikalar optimum olmak zorunda değildir.')
    st.download_button('Senaryo geçmişini indir (.csv)',df.to_csv(index=False,sep=';',decimal=',').encode('utf-8-sig'),'senaryolar.csv','text/csv',key='senaryo_indir')


def adim_adim_goster(p,r):
    st.markdown('#### Sayısal çözüm adımları')
    st.write(f"D = {p['D']:g}, A = {p['A']:g}, A_ek = {p['A_ek']:g}, h = {p['h']:g}, g = {p['g']:g}, C = {p['C']:g}")
    if p['oranli']:
        st.latex(rf"h = iC = \frac{{{p['i']:g}}}{{100}} \cdot {p['C']:g} = {p['h']:.6g}")
    a=p['A']+p['A_ek']
    alfa=(p['h'] if p['h_baz']==BAZ_ORT else 0)+(p['g'] if p['ek_baz']==BAZ_ORT else 0)
    beta=(p['h'] if p['h_baz']==BAZ_MAKS else 0)+(p['g'] if p['ek_baz']==BAZ_MAKS else 0)
    st.write(f'1. Toplam sipariş maliyeti a = {a:g}; ortalama stok esaslı katsayı α = {alfa:g}; maksimum stok esaslı katsayı β = {beta:g}.')
    if p['model']==4:
        st.latex(rf"Q^*=\sqrt{{\frac{{2\cdot {p['D']:g}\cdot {a:g}}}{{{alfa:g}+2\cdot {beta:g}}}}}={r['q']:.6g}")
    else:
        ph,pi=p['pi_hat'],p['pi']
        st.latex(rf"Q^*=\sqrt{{\frac{{2\cdot {a:g}\cdot {p['D']:g}({alfa:g}+{ph:g})-({pi:g}\cdot {p['D']:g})^2}}{{{ph:g}({alfa:g}+2\cdot {beta:g})-({beta:g})^2}}}}={r['q']:.6g}")
        st.latex(rf"b^*=\frac{{({alfa:g}+{beta:g})\cdot {r['q']:.6g}-{pi:g}\cdot {p['D']:g}}}{{{alfa:g}+{ph:g}}}={r['b_surekli']:.6g}")
    st.write(f"2. Yuvarlama: Q = {r['Q']} ve b = {r['b']}.")
    st.latex(rf"\bar I=\frac{{({r['Q']}-{r['b']})^2}}{{2\cdot {r['Q']}}}={r['I_ort']:.6g},\quad I_{{max}}={r['I_max']}")
    m=politika_maliyeti(p,r['Q'],r['b'])
    st.write('3. Yıllık maliyet bileşenleri:')
    st.latex(rf"K={m['siparis']:.2f}+{m['stok']:.2f}+{m['depo']:.2f}+{m['yoksatma']:.2f}+{m['satin_alma']:.2f}\approx {m['toplam']:.2f}")
    st.caption('Sırasıyla sipariş (ek dahil), stokta bulundurma, ek depo, yoksatma ve satın alma maliyetleri. Bileşenler ekranda iki ondalıkla gösterilir.')


def sonuclari_goster():
    """Sonuçları hesaplar ve Temel Sonuçlar, Maliyet Analizi, Stok Seviyesi Grafiği ve Raporlama
    sekmelerine bölerek gösterir (açılır pencerede; pencere desteklenmiyorsa Sonuçlar sekmesinde)."""
    sekme_adlari = ["Temel Sonuçlar", "Maliyet Analizi", "Stok Seviyesi Grafiği", "Raporlama",
                    "Duyarlılık Analizi", "Maliyet Eğrisi", "Senaryo Karşılaştırma", "Adım Adım Çözüm"]
    a_toplam = A + A_ek  # Toplam sipariş başına maliyet
    ek_depo_adi = "Ek Depolama Maliyeti (Ī·g)" if ek_baz == BAZ_ORT else "Ek Depolama Maliyeti (I_max·g)"

    # --- MODEL 4 (KLASİK EOQ) ---
    if "Model 4" in sonradan_karsilama:
        Q_surekli = model4_coz(D, a_toplam, h, g_ek, ek_baz, h_baz)
        # Q* tam sayıya yuvarlanır (en az 1 adet); diğer tüm göstergeler bu değerle hesaplanır
        Q_opt = max(1, tam_sayiya_yuvarla(Q_surekli))
        I_max = Q_opt
        I_ort = Q_opt / 2
        T = Q_opt / D
        T_gun = T * 365
        N = D / Q_opt

        siparis_mlyt = (D / Q_opt) * A
        ek_siparis_mlyt = (D / Q_opt) * A_ek
        stok_mlyt = I_ort * h if h_baz == BAZ_ORT else I_max * h
        ek_depo_mlyt = g_ek * (I_ort if ek_baz == BAZ_ORT else I_max)
        satinalma_mlyt = D * C
        K_Q = siparis_mlyt + ek_siparis_mlyt + stok_mlyt + ek_depo_mlyt + satinalma_mlyt

        sk_temel, sk_maliyet, sk_grafik, sk_rapor, sk_duy, sk_egri, sk_senaryo, sk_adim = st.tabs(sekme_adlari)
        c1, c2, c3, c4 = sk_temel.columns(4)
        c1.metric("Optimum Sipariş (Q*)", f"{Q_opt} adet", help=f"Yuvarlama öncesi değer: {Q_surekli:.4f}")
        c2.metric("Ortalama Stok (Ī)", f"{I_ort:.2f} adet")
        c3.metric("Çevrim Süresi (T)", f"{T_gun:.1f} gün")
        c4.metric("Toplam Maliyet K(Q)", f"{K_Q:,.2f} {pb}")
        sk_temel.caption("Q* tam sayıya yuvarlanmıştır; diğer göstergeler ve maliyetler bu değer üzerinden hesaplanmıştır.")

        sk_temel.write("")
        ozet_md = (
            f"*Karar Özeti:* En ekonomik çözüm için her *{T_gun:.1f} günde bir* (yılda {N:.1f} kez) "
            f"*{Q_opt} adet* sipariş vermelisiniz. Toplam yıllık maliyetiniz *{K_Q:,.2f} {pb}* olacaktır."
        )
        sk_temel.success(ozet_md)

        sonuc_listesi = [
            ("Optimum Sipariş Miktarı (Q*)", Q_opt, "adet"),
            ("Ortalama Stok Düzeyi (Ī)", I_ort, "adet"),
            ("Çevrim Süresi (T)", T_gun, "gün"),
            ("Yıllık Sipariş Sayısı (N)", N, "adet/yıl"),
            ("Toplam Yıllık Maliyet K(Q)", K_Q, f"{pb}/yıl"),
        ]
        toplam_adi, toplam_tutar = "TOPLAM MALİYET K(Q)", K_Q
        ozet_duz = (
            f"En ekonomik çözüm için her {tr_say(T_gun, 1)} günde bir (yılda {tr_say(N, 1)} kez) "
            f"{tr_say(Q_opt, 0)} adet sipariş verilmelidir. "
            f"Toplam yıllık maliyet {tr_say(K_Q)} {pb} olarak gerçekleşecektir."
        )

        kalemler = [("Sipariş Verme Maliyeti ((D/Q)·A)", siparis_mlyt)]
        if siparis_ek_var:
            kalemler.append(("Ek Sipariş Maliyeti ((D/Q)·A_ek)", ek_siparis_mlyt))
        if h_baz == BAZ_ORT:
            kalemler.append(("Stokta Bulundurma Maliyeti ((Q/2)·h)", stok_mlyt))
        else:
            kalemler.append(("Stokta Bulundurma Maliyeti (I_max·h)", stok_mlyt))
        if depo_ek_var:
            kalemler.append((ek_depo_adi, ek_depo_mlyt))
        if C > 0:
            kalemler.append(("Satın Alma Maliyeti (D·C)", satinalma_mlyt))

        sol, sag = sk_maliyet.columns([1.1, 1])
        with sol:
            st.dataframe(
                maliyet_tablosu(kalemler, "TOPLAM MALİYET K(Q)", K_Q), hide_index=True, **genis(st.dataframe)
            )
        with sag:
            st.pyplot(maliyet_dagilimi_ciz(kalemler))

        with sk_grafik.expander("Orijinal stok grafiği"):
            st.pyplot(stok_grafigi_ciz(Q_opt, 0, T, T, 0, "Model 4 (EOQ)"))

    # --- MODEL 3 (SONRADAN KARŞILAMALI PERAKENDECİ MODELİ) ---
    else:
        Q_surekli, b_surekli, hata = model3_coz(D, a_toplam, h, g_ek, ek_baz, pi_hat, pi_sabit, h_baz)

        if hata == "ekonomik_degil":
            st.error(
                "*Uyarı:* Girilen zamandan bağımsız sonradan karşılama maliyeti (π) ve/veya ek maliyetler nedeniyle "
                "sonradan karşılama yapmak ekonomik değildir (kök içi negatif/sıfır). "
                "Bu problemde *Model 4 (Yoksatmasız EOQ)* kullanmalısınız."
            )
            return
        if hata == "stok_yok" and h_baz == BAZ_MAKS:
            kalem = "stokta bulundurma maliyeti (h)"
            if depo_ek_var and ek_baz == BAZ_MAKS:
                kalem += " ve ek depolama maliyeti (g)"
            st.error(
                f"*Uyarı:* Maksimum stok üzerinden hesaplanan {kalem}, zamana bağlı sonradan karşılama maliyetine "
                "(π̂) göre çok yüksek olduğundan optimum çözümde elde stok bulundurulmamaktadır (talebin tamamı "
                "sonradan karşılanır). Lütfen bu maliyetleri ve π̂ değerini kontrol ediniz."
            )
            return
        if hata == "stok_yok":
            st.error(
                "*Uyarı:* Ek depolama maliyeti (g), zamana bağlı sonradan karşılama maliyetine (π̂) göre çok yüksek "
                "olduğundan optimum çözümde elde stok bulundurulmamaktadır (b* ≥ Q*). "
                "Lütfen g ve π̂ değerlerini kontrol ediniz."
            )
            return
        if b_surekli <= 0:
            st.warning(
                "*Uyarı:* Hesaplanan b* ≤ 0 çıktı. Bu π değeriyle müşteriyi bekletmek (sonradan karşılama) "
                "ekonomik değildir; sistem otomatik olarak yoksatmasız çözüme (Model 4) yakınsar."
            )
            return
        model_baslik = "Model 3 (π > 0)" if pi_var_mi else "Model 3 (π = 0)"

        # Q* ve b* tam sayıya yuvarlanır (Q* en az 1 adet); diğer tüm göstergeler bu değerlerle hesaplanır
        Q_opt = max(1, tam_sayiya_yuvarla(Q_surekli))
        b_opt = tam_sayiya_yuvarla(b_surekli)

        I_max = Q_opt - b_opt
        I_ort = ((Q_opt - b_opt) ** 2) / (2 * Q_opt)
        B_ort = (b_opt ** 2) / (2 * Q_opt)

        t1 = (Q_opt - b_opt) / D
        t2 = b_opt / D
        T = t1 + t2
        N = D / Q_opt

        siparis_mlyt = (D / Q_opt) * A
        ek_siparis_mlyt = (D / Q_opt) * A_ek
        stok_mlyt = I_ort * h if h_baz == BAZ_ORT else I_max * h
        ek_depo_mlyt = g_ek * (I_ort if ek_baz == BAZ_ORT else I_max)
        zamana_bagli_mlyt = B_ort * pi_hat
        zamandan_bagimsiz_mlyt = (D / Q_opt) * pi_sabit * b_opt
        satinalma_mlyt = D * C
        K_Qb = (
            siparis_mlyt
            + ek_siparis_mlyt
            + stok_mlyt
            + ek_depo_mlyt
            + zamana_bagli_mlyt
            + zamandan_bagimsiz_mlyt
            + satinalma_mlyt
        )

        sk_temel, sk_maliyet, sk_grafik, sk_rapor, sk_duy, sk_egri, sk_senaryo, sk_adim = st.tabs(sekme_adlari)
        c1, c2, c3, c4 = sk_temel.columns(4)
        c1.metric("Optimum Sipariş (Q*)", f"{Q_opt} adet", help=f"Yuvarlama öncesi değer: {Q_surekli:.4f}")
        c2.metric("Maks. Yoksatma (b*)", f"{b_opt} adet", help=f"Yuvarlama öncesi değer: {b_surekli:.4f}")
        c3.metric("Maks. Stok (Q*-b*)", f"{I_max} adet")
        c4.metric("Toplam Maliyet K(Q,b)", f"{K_Qb:,.2f} {pb}")

        sk_temel.write("")
        c5, c6, c7, c8 = sk_temel.columns(4)
        c5.metric("Ortalama Stok (Ī)", f"{I_ort:.2f} adet")
        c6.metric("Ort. Yoksatma (B̄)", f"{B_ort:.2f} adet")
        c7.metric("Stoklu Süre (t1)", f"{t1 * 365:.1f} gün")
        c8.metric("Yoksatma Süresi (t2)", f"{t2 * 365:.1f} gün")
        sk_temel.caption(
            "Q* ve b* tam sayıya yuvarlanmıştır; diğer göstergeler ve maliyetler bu değerler üzerinden hesaplanmıştır."
        )

        sk_temel.write("")
        ozet_md = (
            f"*Karar Özeti:* Her *{T * 365:.1f} günde bir* (yılda {N:.1f} kez) *{Q_opt} adet* sipariş vermelisiniz. "
            f"Stoklarınız *{t1 * 365:.1f} gün* boyunca talebi karşılayacak, kalan *{t2 * 365:.1f} günde* ise en fazla "
            f"*{b_opt} adet* talep sonradan karşılanmak üzere bekletilecektir. Toplam yıllık maliyet: *{K_Qb:,.2f} {pb}*."
        )
        sk_temel.success(ozet_md)

        sonuc_listesi = [
            ("Optimum Sipariş Miktarı (Q*)", Q_opt, "adet"),
            ("Maksimum Yoksatma Miktarı (b*)", b_opt, "adet"),
            ("Maksimum Stok Düzeyi (Q* - b*)", I_max, "adet"),
            ("Ortalama Stok Düzeyi (Ī)", I_ort, "adet"),
            ("Ortalama Yoksatma Düzeyi (B̄)", B_ort, "adet"),
            ("Stoklu Süre (t1)", t1 * 365, "gün"),
            ("Yoksatma Süresi (t2)", t2 * 365, "gün"),
            ("Çevrim Süresi (T)", T * 365, "gün"),
            ("Yıllık Sipariş Sayısı (N)", N, "adet/yıl"),
            ("Toplam Yıllık Maliyet K(Q,b)", K_Qb, f"{pb}/yıl"),
        ]
        toplam_adi, toplam_tutar = "TOPLAM MALİYET K(Q,b)", K_Qb
        ozet_duz = (
            f"Her {tr_say(T * 365, 1)} günde bir (yılda {tr_say(N, 1)} kez) {tr_say(Q_opt, 0)} adet sipariş "
            f"verilmelidir. Stoklar {tr_say(t1 * 365, 1)} gün boyunca talebi karşılayacak; kalan "
            f"{tr_say(t2 * 365, 1)} günde ise en fazla {tr_say(b_opt, 0)} adet talep sonradan karşılanmak "
            f"üzere bekletilecektir. Toplam yıllık maliyet {tr_say(K_Qb)} {pb} olarak gerçekleşecektir."
        )

        kalemler = [("Sipariş Verme Maliyeti ((D/Q)·A)", siparis_mlyt)]
        if siparis_ek_var:
            kalemler.append(("Ek Sipariş Maliyeti ((D/Q)·A_ek)", ek_siparis_mlyt))
        if h_baz == BAZ_ORT:
            kalemler.append(("Stokta Bulundurma Maliyeti (Ī·h)", stok_mlyt))
        else:
            kalemler.append(("Stokta Bulundurma Maliyeti (I_max·h)", stok_mlyt))
        if depo_ek_var:
            kalemler.append((ek_depo_adi, ek_depo_mlyt))
        kalemler.append(("Zamana Bağlı Sonradan Karş. Maliyeti (B̄·π̂)", zamana_bagli_mlyt))
        if pi_var_mi:
            kalemler.append(("Zamandan Bağımsız Sonradan Karş. Maliyeti ((D/Q)·π·b)", zamandan_bagimsiz_mlyt))
        if C > 0:
            kalemler.append(("Satın Alma Maliyeti (D·C)", satinalma_mlyt))

        sol, sag = sk_maliyet.columns([1.1, 1])
        with sol:
            st.dataframe(
                maliyet_tablosu(kalemler, "TOPLAM MALİYET K(Q,b)", K_Qb), hide_index=True, **genis(st.dataframe)
            )
        with sag:
            st.pyplot(maliyet_dagilimi_ciz(kalemler))

        with sk_grafik.expander("Orijinal stok grafiği"):
            st.pyplot(stok_grafigi_ciz(Q_opt, b_opt, T, t1, t2, model_baslik))

    # --- İNTERAKTİF ANALİZLER (her iki model için ortak) ---
    p = analiz_girdileri()
    r = analiz_coz(p)
    with sk_grafik:
        stok_simulasyon_goster(p, r)
    with sk_maliyet:
        with st.expander("İnteraktif maliyet dağılımı"):
            fig = go.Figure(go.Bar(x=[t for _,t in kalemler],y=[a for a,_ in kalemler],orientation='h',marker_color=MAVI,
                                   hovertemplate='%{y}<br>%{x:,.2f} '+pb+'/yıl<extra></extra>'))
            fig.update_layout(xaxis_title=f'{pb}/yıl',height=350)
            plot_goster(fig,'maliyet_dagilimi_interaktif')
    with sk_duy:
        duyarlilik_goster(p,r)
    with sk_egri:
        maliyet_egrisi_goster(p,r)
    with sk_senaryo:
        senaryolar_goster(p,r)
    with sk_adim:
        adim_adim_goster(p,r)

    # --- RAPORLAMA (her iki model için ortak) ---
    sk_rapor.caption(
        "Hesaplama sonuçlarını resmi rapor olarak indirebilirsiniz. CSV dosyası Excel'de doğrudan açılır "
        "(noktalı virgül ayraçlı, Türkçe sayı biçimli)."
    )
    simdi = rapor_zamani()
    rapor_no = f"STK-{simdi:%Y%m%d-%H%M%S}"
    txt_icerik = rapor_metni(sonuc_listesi, ozet_duz, kalemler, toplam_adi, toplam_tutar, simdi, rapor_no)
    csv_icerik = rapor_csv(sonuc_listesi, ozet_duz, kalemler, toplam_adi, toplam_tutar, simdi, rapor_no)
    dosya_tabani = f"stok_raporu_{simdi:%Y%m%d_%H%M}"

    r1, r2 = sk_rapor.columns(2)
    with r1:
        st.download_button(
            "Resmi Raporu İndir (.txt)",
            data=txt_icerik.encode("utf-8"),
            file_name=f"{dosya_tabani}.txt",
            mime="text/plain",
            **genis(st.download_button),
        )
    with r2:
        st.download_button(
            "Maliyet Tablosunu İndir (.csv · Excel)",
            data=csv_icerik.encode("utf-8-sig"),
            file_name=f"{dosya_tabani}.csv",
            mime="text/csv",
            **genis(st.download_button),
        )


def _acilir_pencere(baslik, fonk):
    """Streamlit sürümü destekliyorsa fonk'u açılır pencere (st.dialog) olarak döndürür; desteklemiyorsa None."""
    pencere = getattr(st, "dialog", None) or getattr(st, "experimental_dialog", None)
    return pencere(baslik, width="large")(fonk) if pencere else None


# ------------------------------------------
# SEKME: SONUÇLAR (sonuçlar ve grafikler açılır pencerede)
# ------------------------------------------
sonuc_penceresi = _acilir_pencere("Stok Planı Sonuçları", sonuclari_goster)
pencereyi_ac = stok_plani_olustur
with sekme_sonuc:
    if sonuc_penceresi is None:
        sonuclari_goster()  # Açılır pencereyi desteklemeyen eski Streamlit sürümlerinde sonuçlar bu sekmede gösterilir
    else:
        st.info(
            "Sonuçlar ve grafikler ayrı bir pencerede açılır. Pencerede Temel Sonuçlar, Maliyet Analizi, "
            "Stok Seviyesi Grafiği ve Raporlama sekmeleri yer alır. Ayrıca duyarlılık analizi, maliyet eğrisi, "
            "senaryo karşılaştırma ve adım adım çözüm sekmelerini kullanabilirsiniz."
        )
        if st.button("Sonuçları ve Grafikleri Aç", type="primary"):
            pencereyi_ac = True

if pencereyi_ac and sonuc_penceresi is not None:
    sonuc_penceresi()
