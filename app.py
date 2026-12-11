"""Perakendeci Stok Modelleri Bilgi Sistemi - tek dosya.

Sayfalar: Hesaplayıcı, Ürün Tanımlama, Ürün Analizi, Portföy Karşılaştırma, Başabaş Analizi, Rapor.
Gerekli paketler: streamlit (>=1.36), pandas, matplotlib, plotly
"""
import csv
import inspect
import io
import math
import textwrap
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

import matplotlib.pyplot as plt
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

st.set_page_config(
    page_title="Perakendeci Stok Bilgi Sistemi",
    page_icon="📦",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ==========================================
# ÜRÜN TABANLI SAYFALAR İÇİN ORTAK YARDIMCILAR
# ==========================================
# ==========================================
# SABİTLER
# ==========================================
LACIVERT = "#0B2545"
MAVI = "#1F4E79"
ACIK_MAVI = "#8DA9C4"
KIRMIZI = "#B23A48"
GRI = "#5B6776"
TURUNCU = "#E0A458"
YESIL = "#4A7C59"

BAZ_ORT = "Ortalama stok üzerinden (Ī)"
BAZ_MAKS = "Maksimum stok üzerinden (I_max)"
BAZ_SECENEKLERI = {"Ortalama stok": BAZ_ORT, "Maksimum stok": BAZ_MAKS}

PARA_BIRIMLERI = {
    "TL": ("₺ TL", "Türk Lirası (TL)"),
    "USD": ("$ USD", "ABD Doları (USD)"),
    "EUR": ("€ EUR", "Euro (EUR)"),
}

# Ürün tablosu sütunları
K_AD = "Ürün Adı"
K_D = "Yıllık Talep (D)"
K_A = "Sipariş Maliyeti (A)"
K_H = "Stok Maliyeti (h)"
K_C = "Birim Maliyet (C)"
K_PIH = "Bekletme Maliyeti (π̂)"
K_PI = "Sabit Bekletme Maliyeti (π)"
K_AEK = "Ek Sipariş Maliyeti (A_ek)"
K_G = "Ek Depolama Maliyeti (g)"
K_BAZ = "Ek Depolama Bazı"
SAYISAL = [K_D, K_A, K_H, K_C, K_PIH, K_PI, K_AEK, K_G]
KOLONLAR = [K_AD] + SAYISAL + [K_BAZ]

BILESENLER = [
    "Sipariş Verme",
    "Ek Sipariş",
    "Stokta Bulundurma",
    "Ek Depolama",
    "Sonradan Karşılama",
    "Satın Alma",
]
BILESEN_RENK = {
    "Sipariş Verme": MAVI,
    "Ek Sipariş": ACIK_MAVI,
    "Stokta Bulundurma": "#6C8EAD",
    "Ek Depolama": TURUNCU,
    "Sonradan Karşılama": KIRMIZI,
    "Satın Alma": YESIL,
}


def genis(fonk):
    """Streamlit sürümüne göre tam genişlik parametresini döndürür."""
    try:
        if "width" in inspect.signature(fonk).parameters:
            return {"width": "stretch"}
    except (TypeError, ValueError):
        pass
    return {"use_container_width": True}


# ==========================================
# OPTİMİZASYON FONKSİYONLARI (app.py ile aynı)
# ==========================================
def model4_coz(D, a, h, g, baz):
    """Model 4 (Klasik EOQ)."""
    h_etkin = h + g if baz == BAZ_ORT else h + 2 * g
    return math.sqrt((2 * D * a) / h_etkin)


def model3_coz(D, a, h, g, baz, pi_hat, pi):
    """Model 3 (Sonradan karşılamalı). (Q, b, hata_kodu) döndürür."""
    if baz == BAZ_MAKS and g > 0:
        pay = 2 * a * D * (h + pi_hat) - (pi * D) ** 2
        payda = pi_hat * (h + 2 * g) - g ** 2
        if pay <= 0 or payda <= 0:
            return None, None, "ekonomik_degil"
        Q = math.sqrt(pay / payda)
        b = ((h + g) * Q - pi * D) / (h + pi_hat)
        if b >= Q:
            return None, None, "stok_yok"
    else:
        h_e = h + g
        kok_ici = ((2 * a * D) / h_e) - (((pi * D) ** 2) / (h_e * (h_e + pi_hat)))
        if kok_ici <= 0:
            return None, None, "ekonomik_degil"
        Q = math.sqrt(kok_ici) * math.sqrt((h_e + pi_hat) / pi_hat)
        b = (h_e * Q - pi * D) / (h_e + pi_hat)
    return Q, b, None


def tam_sayiya_yuvarla(x):
    """Yarım yukarı yuvarlama (182,5 → 183 ; 182,49 → 182)."""
    return int(Decimal(repr(round(x, 9))).to_integral_value(rounding=ROUND_HALF_UP))


# ==========================================
# ÜRÜN BAZLI HESAPLAMA
# ==========================================
def hesapla(u, yuvarla=True):
    """Bir ürün için Model 4 ve Model 3 sonuçlarını hesaplar.

    u: {ad, D, A, h, C, pi_hat, pi, A_ek, g, baz}
    yuvarla=True ise Q* ve b* uygulamadaki gibi tam sayıya yuvarlanır;
    False ise sürekli (yuvarlamasız) değerler kullanılır (eğri çizimleri için).
    """
    D, A, h, C = u["D"], u["A"], u["h"], u["C"]
    pi_hat, pi, A_ek, g, baz = u["pi_hat"], u["pi"], u["A_ek"], u["g"], u["baz"]
    a = A + A_ek

    # --- Model 4 ---
    Q4 = model4_coz(D, a, h, g, baz)
    if yuvarla:
        Q4 = max(1, tam_sayiya_yuvarla(Q4))
    I_ort4 = Q4 / 2
    kal4 = {
        "Sipariş Verme": (D / Q4) * A,
        "Ek Sipariş": (D / Q4) * A_ek,
        "Stokta Bulundurma": I_ort4 * h,
        "Ek Depolama": g * (I_ort4 if baz == BAZ_ORT else Q4),
        "Sonradan Karşılama": 0.0,
        "Satın Alma": D * C,
    }
    m4 = {
        "Q": Q4,
        "b": 0.0,
        "I_max": Q4,
        "I_ort": I_ort4,
        "T_gun": Q4 / D * 365,
        "N": D / Q4,
        "kalemler": kal4,
    }
    m4["K"] = sum(kal4.values())
    m4["K_degisken"] = m4["K"] - kal4["Satın Alma"]

    # --- Model 3 ---
    Q3, b3, hata = model3_coz(D, a, h, g, baz, pi_hat, pi)
    if hata is None and b3 <= 0:
        hata = "b_negatif"
    m3 = None
    if hata is None:
        if yuvarla:
            Q3 = max(1, tam_sayiya_yuvarla(Q3))
            b3 = min(tam_sayiya_yuvarla(b3), Q3)
        I_max3 = Q3 - b3
        I_ort3 = (I_max3 ** 2) / (2 * Q3)
        B_ort3 = (b3 ** 2) / (2 * Q3)
        kal3 = {
            "Sipariş Verme": (D / Q3) * A,
            "Ek Sipariş": (D / Q3) * A_ek,
            "Stokta Bulundurma": I_ort3 * h,
            "Ek Depolama": g * (I_ort3 if baz == BAZ_ORT else I_max3),
            "Sonradan Karşılama": B_ort3 * pi_hat + (D / Q3) * pi * b3,
            "Satın Alma": D * C,
        }
        m3 = {
            "Q": Q3,
            "b": b3,
            "I_max": I_max3,
            "I_ort": I_ort3,
            "B_ort": B_ort3,
            "t1_gun": I_max3 / D * 365,
            "t2_gun": b3 / D * 365,
            "T_gun": Q3 / D * 365,
            "N": D / Q3,
            "kalemler": kal3,
        }
        m3["K"] = sum(kal3.values())
        m3["K_degisken"] = m3["K"] - kal3["Satın Alma"]

    return {"m4": m4, "m3": m3, "hata": hata}


def ozet(s):
    """Politika önerisi ve tasarruf bilgisi."""
    m3, m4 = s["m3"], s["m4"]
    if m3 is not None and m3["K"] < m4["K"]:
        tas = m4["K"] - m3["K"]
        return {"oner": "Model 3", "tasarruf": tas, "tasarruf_yuzde": tas / m4["K_degisken"] * 100}
    return {"oner": "Model 4", "tasarruf": 0.0, "tasarruf_yuzde": 0.0}


def neden_metni(s):
    """Model 4'ün neden önerildiğini açıklar."""
    if s["m3"] is None:
        if s["hata"] == "ekonomik_degil":
            return (
                "Zamandan bağımsız bekletme maliyeti (π) ve/veya ek maliyetler nedeniyle sonradan karşılama "
                "yapmak ekonomik değildir."
            )
        if s["hata"] == "stok_yok":
            return (
                "Ek depolama maliyeti (g), zamana bağlı bekletme maliyetine (π̂) göre çok yüksektir; "
                "optimum çözümde elde stok bulundurulmamaktadır."
            )
        return "Hesaplanan b* ≤ 0 çıkmıştır; müşteriyi bekletmek bu parametrelerle ekonomik değildir."
    return "Yuvarlama sonrası iki politikanın maliyeti eşit çıkmıştır ya da yoksatmasız politika daha ucuzdur."


# ==========================================
# ÜRÜN LİSTESİ (oturum durumu)
# ==========================================
def bos_tablo():
    veri = {K_AD: pd.Series(dtype="object")}
    for k in SAYISAL:
        veri[k] = pd.Series(dtype="float64")
    veri[K_BAZ] = pd.Series(dtype="object")
    return pd.DataFrame(veri)


def ornek_urunler():
    satirlar = [
        ["Süt (1 L)", 20000, 80, 1.2, 0, 8, 0, 0, 0, "Ortalama stok"],
        ["Dizüstü Bilgisayar", 800, 250, 90, 0, 120, 1, 0, 0, "Ortalama stok"],
        ["Beyaz Eşya", 1500, 300, 40, 0, 30, 2, 100, 3, "Ortalama stok"],
        ["Taze Meyve", 9000, 60, 4, 0, 3, 6, 0, 0, "Ortalama stok"],
        ["Kırtasiye Seti", 3000, 40, 2, 0, 10, 0.1, 0, 0.5, "Maksimum stok"],
        ["Yedek Parça", 450, 120, 15, 0, 20, 2, 0, 0, "Ortalama stok"],
    ]
    return pd.DataFrame(satirlar, columns=KOLONLAR)


def _sayi(v):
    try:
        if v is None or pd.isna(v):
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def urunleri_oku():
    """Oturumdaki ürün tablosunu okur. (geçerli ürün listesi, uyarı mesajları) döndürür."""
    df = st.session_state.get("urunler_df")
    urunler, uyarilar, kullanilan = [], [], set()
    if df is None or len(df) == 0:
        return urunler, uyarilar

    for i, (_, r) in enumerate(df.iterrows(), start=1):
        ham = r.get(K_AD)
        ad = "" if (ham is None or (not isinstance(ham, str) and pd.isna(ham))) else str(ham).strip()
        deger = {k: _sayi(r.get(k)) for k in SAYISAL}

        if not ad and all(v is None for v in deger.values()):
            continue  # tamamen boş satır

        etiket = ad or f"Ürün {i}"
        eksik = []
        for kod, k in (("D", K_D), ("A", K_A), ("h", K_H), ("π̂", K_PIH)):
            if deger[k] is None or deger[k] <= 0:
                eksik.append(kod)
        if eksik:
            uyarilar.append(
                f"Satır {i} ({etiket}): {', '.join(eksik)} değeri eksik ya da sıfırdan büyük değil; "
                "bu ürün analiz dışı bırakıldı."
            )
            continue

        if etiket in kullanilan:
            etiket = f"{etiket} (satır {i})"
        kullanilan.add(etiket)

        def opsiyonel(k):
            v = deger[k]
            return 0.0 if v is None or v < 0 else v

        urunler.append(
            {
                "ad": etiket,
                "D": deger[K_D],
                "A": deger[K_A],
                "h": deger[K_H],
                "C": opsiyonel(K_C),
                "pi_hat": deger[K_PIH],
                "pi": opsiyonel(K_PI),
                "A_ek": opsiyonel(K_AEK),
                "g": opsiyonel(K_G),
                "baz": BAZ_SECENEKLERI.get(r.get(K_BAZ), BAZ_ORT),
            }
        )
    return urunler, uyarilar


def para_birimi():
    return st.session_state.get("pb_urun", "TL")


# ==========================================
# SAYFA ŞABLONU
# ==========================================
def tema():
    st.markdown(
        f"""
        <style>
        #MainMenu, footer {{ visibility: hidden; }}
        .block-container {{ padding-top: 2rem; padding-bottom: 3rem; max-width: 1280px; }}
        .hero {{
            background: linear-gradient(120deg, {LACIVERT} 0%, {MAVI} 100%);
            color: #FFFFFF; padding: 1.4rem 2rem; border-radius: 10px; margin-bottom: 1.2rem;
        }}
        .hero h1 {{ color: #FFFFFF; font-size: 1.6rem; font-weight: 700; margin: 0 0 0.3rem 0; padding: 0; }}
        .hero p {{ color: #D6E2F0; font-size: 0.97rem; margin: 0; }}
        .rozet {{
            display: inline-block; background: #E3ECF6; color: {MAVI}; border: 1px solid #C5D5E8;
            padding: 0.25rem 0.8rem; border-radius: 999px; font-size: 0.85rem; font-weight: 600;
            margin-bottom: 0.8rem;
        }}
        h2, h3 {{ color: {LACIVERT}; font-weight: 650; }}
        .bolum {{
            color: {LACIVERT}; font-size: 1.05rem; font-weight: 650; border-bottom: 2px solid #D5DEE9;
            padding-bottom: 0.35rem; margin: 1.4rem 0 0.9rem 0;
        }}
        div[data-testid="stMetric"] {{
            background: #FFFFFF; border: 1px solid #DDE3EA; border-left: 4px solid {MAVI};
            border-radius: 8px; padding: 0.9rem 1rem; box-shadow: 0 1px 3px rgba(11, 37, 69, 0.06);
        }}
        div[data-testid="stMetric"] label, div[data-testid="stMetricLabel"] p {{
            color: {GRI}; font-size: 0.82rem; font-weight: 600;
        }}
        div[data-testid="stMetricValue"] {{ color: {LACIVERT}; font-weight: 700; }}
        section[data-testid="stSidebar"] {{ border-right: 1px solid #D5DEE9; }}
        div.stButton > button[kind="primary"] {{
            background: {MAVI}; border: 1px solid {MAVI}; color: #FFFFFF; font-weight: 600;
            border-radius: 6px;
        }}
        div.stButton > button[kind="primary"]:hover {{ background: {LACIVERT}; border-color: {LACIVERT}; }}
        button[data-baseweb="tab"] {{ font-weight: 600; }}
        .bos-durum {{
            background: #FFFFFF; border: 1px dashed #B9C7D9; border-radius: 10px;
            padding: 2.2rem 1.5rem; text-align: center; color: {GRI};
        }}
        .bos-durum b {{ color: {LACIVERT}; }}
        </style>
        """,
        unsafe_allow_html=True,
    )


def hero(baslik, aciklama):
    st.markdown(
        f'<div class="hero"><h1>{baslik}</h1><p>{aciklama}</p></div>',
        unsafe_allow_html=True,
    )


def bolum(baslik):
    st.markdown(f'<div class="bolum">{baslik}</div>', unsafe_allow_html=True)


def urun_yoksa_dur(urunler, uyarilar):
    for m in uyarilar:
        st.warning(m)
    if not urunler:
        st.markdown(
            """
            <div class="bos-durum">
                <b>Henüz tanımlı ürün yok.</b><br>
                Sol menüden <b>Ürün Tanımlama</b> sayfasını açıp ürünlerinizi ekleyin
                ya da örnek ürünleri yükleyin.
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.stop()


# ==========================================
# BİÇİMLENDİRME
# ==========================================
def tr_say(x, nd=2, binlik=True):
    """Sayıyı Türkçe biçimde yazar (1.234,56)."""
    s = f"{x:,.{nd}f}" if binlik else f"{x:.{nd}f}"
    return s.replace(",", "§").replace(".", ",").replace("§", ".")


# ==========================================
# PLOTLY GRAFİKLERİ
# ==========================================
def duzen(fig, baslik, x_baslik=None, y_baslik=None, yukseklik=400):
    fig.update_layout(
        title=dict(text=baslik, font=dict(color=LACIVERT, size=15), x=0.0),
        template="plotly_white",
        height=yukseklik,
        margin=dict(l=10, r=10, t=60, b=10),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        xaxis_title=x_baslik,
        yaxis_title=y_baslik,
        hovermode="closest",
    )
    return fig


def stok_grafigi(Q, b, D, baslik):
    """Stok seviyesi grafiği (2 çevrim, x ekseni gün)."""
    T = Q / D * 365
    t1 = (Q - b) / D * 365
    I_max = Q - b
    if b <= 0:
        x = [0, 0, T, T, 2 * T]
        y = [0, Q, 0, Q, 0]
    else:
        x = [0, 0, t1, T, T, T + t1, 2 * T]
        y = [0, I_max, 0, -b, I_max, 0, -b]

    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=x,
            y=[max(v, 0) for v in y],
            mode="lines",
            line=dict(width=0),
            fill="tozeroy",
            fillcolor="rgba(31,78,121,0.18)",
            name="Elde bulunan stok",
            hoverinfo="skip",
        )
    )
    if b > 0:
        fig.add_trace(
            go.Scatter(
                x=x,
                y=[min(v, 0) for v in y],
                mode="lines",
                line=dict(width=0),
                fill="tozeroy",
                fillcolor="rgba(178,58,72,0.25)",
                name="Sonradan karşılama (b)",
                hoverinfo="skip",
            )
        )
    fig.add_trace(
        go.Scatter(
            x=x,
            y=y,
            mode="lines",
            line=dict(color=MAVI, width=2.5),
            name="Stok seviyesi",
            hovertemplate="Gün %{x:.1f}<br>Stok: %{y:.0f} adet<extra></extra>",
        )
    )
    fig.add_hline(y=0, line_color=LACIVERT, line_width=1)
    return duzen(fig, baslik, "Zaman (gün)", "Stok miktarı (adet)", 340)


# ==========================================
# SAYFA 0: HESAPLAYICI (tek ürün için Model 3 / Model 4)
# ==========================================
def sayfa_hesaplayici():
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
    def model4_coz(D, a, h, g, baz):
        """Model 4 (Klasik EOQ). Ortalama stok tabanında h_etkin = h + g,
        maksimum stok tabanında (I_max = Q) h_etkin = h + 2g."""
        h_etkin = h + g if baz == BAZ_ORT else h + 2 * g
        return math.sqrt((2 * D * a) / h_etkin)


    def model3_coz(D, a, h, g, baz, pi_hat, pi):
        """Model 3 (Sonradan karşılamalı). (Q, b, hata_kodu) döndürür."""
        if baz == BAZ_MAKS and g > 0:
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
    with st.sidebar:
        st.markdown("### 1. Adım: Stok ve Yoksatma Politikası")

        sonradan_karsilama = st.radio(
            "Stok tükenmesi durumunda işletme politikası nedir?",
            (
                "Sonradan karşılama yapılmaz (Model 4 - Klasik EOQ)",
                "Sonradan karşılama (yoksatma) yapılır (Model 3 - Perakendeci Modeli)",
            ),
        )

        pi_var_mi = False
        if "Model 3" in sonradan_karsilama:
            pi_durumu = st.radio(
                "Sonradan karşılama (yoksatma) maliyet yapısı nasıl işliyor?",
                (
                    "Yalnızca zamana bağlı maliyet uygulanır (π̂)",
                    "Zamana bağlı (π̂) ve zamandan bağımsız (π) maliyet birlikte uygulanır",
                ),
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
            help="Tüm maliyetleri seçilen para biriminde girin; kur dönüşümü yapılmaz. Para birimi Q* ve b*'yi "
            "değiştirmez, yalnızca maliyetlerin hangi birimle gösterileceğini belirler.",
        )

        D = st.number_input("Yıllık Talep (D) [adet/yıl]", min_value=0.01, value=1000.0, step=50.0)
        A = sayi_girisi(f"Sipariş Verme Maliyeti (A) [{pb}/sipariş]", "A", 100.0, min_value=0.01, step=10.0)

        h_durumu = st.radio(
            "Depolama maliyeti (h) hangi esasa göre belirlensin?",
            (
                "Birim depolama maliyeti doğrudan girilecek (h)",
                "Elde tutma oranı ile hesaplanacak (h = i × C)",
            ),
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
            )
            i_oran = i_yuzde / 100.0
            h = i_oran * C
            st.info(f"Hesaplanan h = i × C = {i_oran:.2f} × {C:.2f} = {h:.4f} {pb}/adet-yıl")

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
                help="Ortalama stok: g·Ī  |  Maksimum stok: g·I_max (ek depo kapasitesi en yüksek stok düzeyine göre kiralanıyorsa).",
            )

        st.divider()
        if st.button("Stok Planını Oluştur", type="primary", **genis(st.button)):
            st.session_state["hesaplandi"] = True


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
        """Seçili modele ve ek maliyet tercihlerine göre LaTeX formüllerini üretir."""
        A_s = r"(A + A_{ek})" if siparis_ek_var else "A"
        maks = depo_ek_var and ek_baz == BAZ_MAKS

        if "Model 4" in sonradan_karsilama:
            baslik = "Model 4 - Klasik EOQ (sonradan karşılama yok)"
            H = "h" if not depo_ek_var else ("(h+2g)" if maks else "(h+g)")
            q = r"Q^* = \sqrt{\dfrac{2@A@D}{@H@}}".replace("@A@", A_s).replace("@H@", H)
            k = r"K(Q) = \dfrac{D}{Q}@A@ + \dfrac{Q}{2}h".replace("@A@", A_s)
            if depo_ek_var:
                k += r" + Q\,g" if maks else r" + \dfrac{Q}{2}g"
            k += " + DC"
            return baslik, [q, k]

        baslik = "Model 3 - Perakendeci Modeli (π > 0)" if pi_var_mi else "Model 3 - Perakendeci Modeli (π = 0)"
        if not maks:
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

        k = r"K(Q,b) = \dfrac{D}{Q}@A@ + \dfrac{(Q-b)^2}{2Q}h + \dfrac{b^2}{2Q}\hat{\pi}".replace("@A@", A_s)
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

        a_toplam = A + A_ek  # Toplam sipariş başına maliyet
        ek_depo_adi = "Ek Depolama Maliyeti (Ī·g)" if ek_baz == BAZ_ORT else "Ek Depolama Maliyeti (I_max·g)"

        # --- MODEL 4 (KLASİK EOQ) ---
        if "Model 4" in sonradan_karsilama:
            Q_surekli = model4_coz(D, a_toplam, h, g_ek, ek_baz)
            # Q* tam sayıya yuvarlanır (en az 1 adet); diğer tüm göstergeler bu değerle hesaplanır
            Q_opt = max(1, tam_sayiya_yuvarla(Q_surekli))
            I_max = Q_opt
            I_ort = Q_opt / 2
            T = Q_opt / D
            T_gun = T * 365
            N = D / Q_opt

            siparis_mlyt = (D / Q_opt) * A
            ek_siparis_mlyt = (D / Q_opt) * A_ek
            stok_mlyt = I_ort * h
            ek_depo_mlyt = g_ek * (I_ort if ek_baz == BAZ_ORT else I_max)
            satinalma_mlyt = D * C
            K_Q = siparis_mlyt + ek_siparis_mlyt + stok_mlyt + ek_depo_mlyt + satinalma_mlyt

            bolum("Temel Sonuçlar")
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Optimum Sipariş (Q*)", f"{Q_opt} adet", help=f"Yuvarlama öncesi değer: {Q_surekli:.4f}")
            c2.metric("Ortalama Stok (Ī)", f"{I_ort:.2f} adet")
            c3.metric("Çevrim Süresi (T)", f"{T_gun:.1f} gün")
            c4.metric("Toplam Maliyet K(Q)", f"{K_Q:,.2f} {pb}")
            st.caption("Q* tam sayıya yuvarlanmıştır; diğer göstergeler ve maliyetler bu değer üzerinden hesaplanmıştır.")

            st.write("")
            ozet_md = (
                f"Karar Özeti: En ekonomik çözüm için her {T_gun:.1f} günde bir (yılda {N:.1f} kez) "
                f"{Q_opt} adet sipariş vermelisiniz. Toplam yıllık maliyetiniz {K_Q:,.2f} {pb} olacaktır."
            )
            st.success(ozet_md)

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
            kalemler.append(("Stokta Bulundurma Maliyeti ((Q/2)·h)", stok_mlyt))
            if depo_ek_var:
                kalemler.append((ek_depo_adi, ek_depo_mlyt))
            if C > 0:
                kalemler.append(("Satın Alma Maliyeti (D·C)", satinalma_mlyt))

            bolum("Maliyet Analizi")
            sol, sag = st.columns([1.1, 1])
            with sol:
                st.dataframe(
                    maliyet_tablosu(kalemler, "TOPLAM MALİYET K(Q)", K_Q), hide_index=True, **genis(st.dataframe)
                )
            with sag:
                st.pyplot(maliyet_dagilimi_ciz(kalemler))

            bolum("Stok Seviyesi Grafiği")
            st.pyplot(stok_grafigi_ciz(Q_opt, 0, T, T, 0, "Model 4 (EOQ)"))

        # --- MODEL 3 (SONRADAN KARŞILAMALI PERAKENDECİ MODELİ) ---
        else:
            Q_surekli, b_surekli, hata = model3_coz(D, a_toplam, h, g_ek, ek_baz, pi_hat, pi_sabit)

            if hata == "ekonomik_degil":
                st.error(
                    "Uyarı: Girilen zamandan bağımsız sonradan karşılama maliyeti (π) ve/veya ek maliyetler nedeniyle "
                    "sonradan karşılama yapmak ekonomik değildir (kök içi negatif/sıfır). "
                    "Bu problemde Model 4 (Yoksatmasız EOQ) kullanmalısınız."
                )
                st.stop()
            if hata == "stok_yok":
                st.error(
                    "Uyarı: Ek depolama maliyeti (g), zamana bağlı sonradan karşılama maliyetine (π̂) göre çok yüksek "
                    "olduğundan optimum çözümde elde stok bulundurulmamaktadır (b* ≥ Q*). "
                    "Lütfen g ve π̂ değerlerini kontrol ediniz."
                )
                st.stop()
            if b_surekli <= 0:
                st.warning(
                    "Uyarı: Hesaplanan b* ≤ 0 çıktı. Bu π değeriyle müşteriyi bekletmek (sonradan karşılama) "
                    "ekonomik değildir; sistem otomatik olarak yoksatmasız çözüme (Model 4) yakınsar."
                )
                st.stop()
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
            stok_mlyt = I_ort * h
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

            bolum("Temel Sonuçlar")
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Optimum Sipariş (Q*)", f"{Q_opt} adet", help=f"Yuvarlama öncesi değer: {Q_surekli:.4f}")
            c2.metric("Maks. Yoksatma (b*)", f"{b_opt} adet", help=f"Yuvarlama öncesi değer: {b_surekli:.4f}")
            c3.metric("Maks. Stok (Q*-b*)", f"{I_max} adet")
            c4.metric("Toplam Maliyet K(Q,b)", f"{K_Qb:,.2f} {pb}")

            st.write("")
            c5, c6, c7, c8 = st.columns(4)
            c5.metric("Ortalama Stok (Ī)", f"{I_ort:.2f} adet")
            c6.metric("Ort. Yoksatma (B̄)", f"{B_ort:.2f} adet")
            c7.metric("Stoklu Süre (t1)", f"{t1 * 365:.1f} gün")
            c8.metric("Yoksatma Süresi (t2)", f"{t2 * 365:.1f} gün")
            st.caption(
                "Q* ve b* tam sayıya yuvarlanmıştır; diğer göstergeler ve maliyetler bu değerler üzerinden hesaplanmıştır."
            )

            st.write("")
            ozet_md = (
                f"Karar Özeti: Her {T * 365:.1f} günde bir (yılda {N:.1f} kez) {Q_opt} adet sipariş vermelisiniz. "
                f"Stoklarınız {t1 * 365:.1f} gün boyunca talebi karşılayacak, kalan {t2 * 365:.1f} günde ise en fazla "
                f"{b_opt} adet talep sonradan karşılanmak üzere bekletilecektir. Toplam yıllık maliyet: {K_Qb:,.2f} {pb}."
            )
            st.success(ozet_md)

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
            kalemler.append(("Stokta Bulundurma Maliyeti (Ī·h)", stok_mlyt))
            if depo_ek_var:
                kalemler.append((ek_depo_adi, ek_depo_mlyt))
            kalemler.append(("Zamana Bağlı Sonradan Karş. Maliyeti (B̄·π̂)", zamana_bagli_mlyt))
            if pi_var_mi:
                kalemler.append(("Zamandan Bağımsız Sonradan Karş. Maliyeti ((D/Q)·π·b)", zamandan_bagimsiz_mlyt))
            if C > 0:
                kalemler.append(("Satın Alma Maliyeti (D·C)", satinalma_mlyt))

            bolum("Maliyet Analizi")
            sol, sag = st.columns([1.1, 1])
            with sol:
                st.dataframe(
                    maliyet_tablosu(kalemler, "TOPLAM MALİYET K(Q,b)", K_Qb), hide_index=True, **genis(st.dataframe)
                )
            with sag:
                st.pyplot(maliyet_dagilimi_ciz(kalemler))

            bolum("Stok Seviyesi Grafiği")
            st.pyplot(stok_grafigi_ciz(Q_opt, b_opt, T, t1, t2, model_baslik))

        # --- RAPORLAMA (her iki model için ortak) ---
        bolum("Raporlama")
        st.caption(
            "Hesaplama sonuçlarını resmi rapor olarak indirebilirsiniz. CSV dosyası Excel'de doğrudan açılır "
            "(noktalı virgül ayraçlı, Türkçe sayı biçimli)."
        )
        simdi = rapor_zamani()
        rapor_no = f"STK-{simdi:%Y%m%d-%H%M%S}"
        txt_icerik = rapor_metni(sonuc_listesi, ozet_duz, kalemler, toplam_adi, toplam_tutar, simdi, rapor_no)
        csv_icerik = rapor_csv(sonuc_listesi, ozet_duz, kalemler, toplam_adi, toplam_tutar, simdi, rapor_no)
        dosya_tabani = f"stok_raporu_{simdi:%Y%m%d_%H%M}"

        r1, r2 = st.columns(2)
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


# ==========================================
# SAYFA: ÜRÜN TANIMLAMA
# ==========================================
def sayfa_urun_tanimlama():
    tema()
    hero(
        "Ürün Tanımlama",
        "Ürünlerinizi ve maliyet parametrelerini tabloya girin. Diğer sayfalar bu listeyi kullanarak her ürün için "
        "en uygun stok politikasını (sonradan karşılamalı / karşılamasız) belirler.",
    )

    if "urunler_df" not in st.session_state:
        st.session_state["urunler_df"] = bos_tablo()

    # --- Para birimi ---
    pb_liste = list(PARA_BIRIMLERI)
    pb_secim = st.radio(
        "Para birimi",
        pb_liste,
        index=pb_liste.index(st.session_state.get("pb_urun", "TL")),
        format_func=lambda kod: PARA_BIRIMLERI[kod][0],
        horizontal=True,
        help="Tüm maliyetleri seçilen para biriminde girin; kur dönüşümü yapılmaz.",
    )
    st.session_state["pb_urun"] = pb_secim

    # --- Hazır işlemler ---
    b1, b2, _ = st.columns([1, 1, 2])
    with b1:
        if st.button("Örnek ürünleri yükle", type="primary", **genis(st.button)):
            st.session_state["urunler_df"] = ornek_urunler()
    with b2:
        if st.button("Listeyi temizle", **genis(st.button)):
            st.session_state["urunler_df"] = bos_tablo()

    bolum("Ürün Tablosu")
    st.caption(
        f"Tablonun altındaki boş satıra tıklayarak ürün ekleyebilir, satırı seçip silebilirsiniz. "
        f"Maliyetler {pb_secim} cinsindendir. Zorunlu alanlar: D, A, h ve π̂."
    )

    st.session_state["urunler_df"] = st.data_editor(
        st.session_state["urunler_df"],
        num_rows="dynamic",
        hide_index=True,
        column_config={
            K_AD: st.column_config.TextColumn(K_AD, help="Ürünün adı"),
            K_D: st.column_config.NumberColumn(K_D, help="adet/yıl", min_value=0.0, format="%.2f"),
            K_A: st.column_config.NumberColumn(K_A, help=f"{pb_secim}/sipariş", min_value=0.0, format="%.2f"),
            K_H: st.column_config.NumberColumn(K_H, help=f"{pb_secim}/adet-yıl", min_value=0.0, format="%.2f"),
            K_C: st.column_config.NumberColumn(
                K_C, help=f"{pb_secim}/adet (opsiyonel; iki politikada da aynıdır, karara etki etmez)", min_value=0.0, format="%.2f"
            ),
            K_PIH: st.column_config.NumberColumn(
                K_PIH, help=f"Zamana bağlı sonradan karşılama maliyeti, {pb_secim}/adet-yıl", min_value=0.0, format="%.2f"
            ),
            K_PI: st.column_config.NumberColumn(
                K_PI, help=f"Zamandan bağımsız sonradan karşılama maliyeti, {pb_secim}/adet (yoksa 0)", min_value=0.0, format="%.2f"
            ),
            K_AEK: st.column_config.NumberColumn(
                K_AEK, help=f"Nakliye vb. her siparişte oluşan ek maliyet, {pb_secim}/sipariş (yoksa 0)", min_value=0.0, format="%.2f"
            ),
            K_G: st.column_config.NumberColumn(
                K_G, help=f"Ek depo kiralama, sigorta vb., {pb_secim}/adet-yıl (yoksa 0)", min_value=0.0, format="%.2f"
            ),
            K_BAZ: st.column_config.SelectboxColumn(
                K_BAZ,
                options=list(BAZ_SECENEKLERI),
                default="Ortalama stok",
                help="Ek depolama maliyeti hangi stok seviyesi üzerinden hesaplanacak?",
            ),
        },
        **genis(st.data_editor),
    )

    urunler, uyarilar = urunleri_oku()
    for m in uyarilar:
        st.warning(m)
    if urunler:
        st.success(
            f"{len(urunler)} ürün analize hazır. Sol menüden **Ürün Analizi** veya **Portföy Karşılaştırma** "
            "sayfasına geçebilirsiniz."
        )
    else:
        st.info("Henüz analize hazır ürün yok. Örnek ürünleri yükleyebilir ya da tabloya kendi ürünlerinizi girebilirsiniz.")

    with st.expander("Sütunlar ne anlama geliyor?"):
        st.markdown(
            """
    - **Yıllık Talep (D):** Ürünün yıllık tüketim miktarı (adet/yıl).
    - **Sipariş Maliyeti (A):** Her sipariş için oluşan sabit maliyet.
    - **Stok Maliyeti (h):** Bir adedin bir yıl stokta tutulma maliyeti.
    - **Birim Maliyet (C):** Satın alma fiyatı (opsiyonel). İki politikada da aynı olduğundan karşılaştırmayı değiştirmez.
    - **Bekletme Maliyeti (π̂):** Müşteriyi bekletmenin (sonradan karşılamanın) adet başına yıllık maliyeti.
    - **Sabit Bekletme Maliyeti (π):** Sonradan karşılanan her adet için bir defaya mahsus maliyet (yoksa 0).
    - **Ek Sipariş Maliyeti (A_ek):** Nakliye, gümrükleme gibi her siparişte oluşan ek maliyet (yoksa 0).
    - **Ek Depolama Maliyeti (g):** Ek depo kirası, sigorta gibi stok miktarına bağlı ek maliyet (yoksa 0).
    - **Ek Depolama Bazı:** g'nin ortalama stok mu, maksimum stok mu üzerinden hesaplanacağı.
            """
        )


# ==========================================
# SAYFA: ÜRÜN ANALIZI
# ==========================================
def sayfa_urun_analizi():
    tema()
    hero(
        "Ürün Analizi",
        "Seçtiğiniz ürün için sonradan karşılamalı (Model 3) ve karşılamasız (Model 4) politikaları karşılaştırın; "
        "hangisinin daha ekonomik olduğunu görün.",
    )

    urunler, uyarilar = urunleri_oku()
    urun_yoksa_dur(urunler, uyarilar)
    pb = para_birimi()

    secim = st.selectbox("Analiz edilecek ürün", range(len(urunler)), format_func=lambda i: urunler[i]["ad"])
    u = urunler[secim]
    s = hesapla(u)
    oz = ozet(s)
    m3, m4 = s["m3"], s["m4"]

    # --- Öneri kartı ---
    if oz["oner"] == "Model 3":
        st.success(
            f"**{u['ad']} için sonradan karşılamalı politika (Model 3) önerilir.** "
            f"Yıllık maliyet {tr_say(m4['K'])} → {tr_say(m3['K'])} {pb}; "
            f"yıllık tasarruf **{tr_say(oz['tasarruf'])} {pb}** "
            f"(satın alma hariç maliyetin %{tr_say(oz['tasarruf_yuzde'], 1)}'i)."
        )
    else:
        st.warning(
            f"**{u['ad']} için sonradan karşılamasız politika (Model 4 - Klasik EOQ) önerilir.** "
            f"Gerekçe: {neden_metni(s)}"
        )

    # --- Özet göstergeler ---
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Model 4 Maliyeti", f"{tr_say(m4['K'])} {pb}", help="Yoksatmasız (Klasik EOQ) toplam yıllık maliyet")
    c2.metric(
        "Model 3 Maliyeti",
        f"{tr_say(m3['K'])} {pb}" if m3 else "Uygulanamaz",
        help="Sonradan karşılamalı toplam yıllık maliyet",
    )
    c3.metric("Yıllık Tasarruf", f"{tr_say(oz['tasarruf'])} {pb}")
    c4.metric("Önerilen Politika", oz["oner"])

    c5, c6, c7, c8 = st.columns(4)
    c5.metric("Model 4: Q*", f"{m4['Q']:.0f} adet")
    c6.metric("Model 3: Q*", f"{m3['Q']:.0f} adet" if m3 else "-")
    c7.metric("Model 3: b*", f"{m3['b']:.0f} adet" if m3 else "-")
    c8.metric("Model 3: Maks. Stok", f"{m3['I_max']:.0f} adet" if m3 else "-")

    tab_mly, tab_stok, tab_talep = st.tabs(["Maliyet Karşılaştırması", "Stok Seviyeleri", "Talep (Tüketim) Duyarlılığı"])

    # ------------------------------------------
    # SEKME: MALİYET
    # ------------------------------------------
    with tab_mly:
        modeller = [("Model 4 (yoksatmasız)", m4)]
        if m3:
            modeller.append(("Model 3 (yoksatmalı)", m3))

        fig = go.Figure()
        for b in BILESENLER:
            degerler = [m["kalemler"][b] for _, m in modeller]
            if max(degerler) <= 0:
                continue
            fig.add_trace(
                go.Bar(
                    name=b,
                    x=[ad for ad, _ in modeller],
                    y=degerler,
                    marker_color=BILESEN_RENK[b],
                    hovertemplate=f"{b}: %{{y:,.2f}} {pb}<extra></extra>",
                )
            )
        for ad, m in modeller:
            fig.add_annotation(
                x=ad, y=m["K"], text=f"<b>{tr_say(m['K'])} {pb}</b>", showarrow=False, yshift=14, font=dict(color=LACIVERT)
            )
        fig.update_layout(barmode="stack")
        duzen(fig, "Yıllık maliyet bileşenleri", None, f"{pb} / yıl", 440)
        st.plotly_chart(fig, **genis(st.plotly_chart))

        tablo = {"Maliyet Kalemi": [b for b in BILESENLER if any(m["kalemler"][b] > 0 for _, m in modeller)]}
        for ad, m in modeller:
            tablo[f"{ad} ({pb}/yıl)"] = [tr_say(m["kalemler"][b]) for b in tablo["Maliyet Kalemi"]]
        st.dataframe(tablo, hide_index=True, **genis(st.dataframe))
        st.caption("Q* ve b* tam sayıya yuvarlanmıştır; maliyetler bu değerler üzerinden hesaplanmıştır.")

    # ------------------------------------------
    # SEKME: STOK SEVİYELERİ
    # ------------------------------------------
    with tab_stok:
        sol, sag = st.columns(2)
        with sol:
            st.plotly_chart(
                stok_grafigi(m4["Q"], 0, u["D"], "Model 4 (yoksatmasız)"), **genis(st.plotly_chart)
            )
            st.caption(f"Çevrim süresi: {tr_say(m4['T_gun'], 1)} gün · Yılda {tr_say(m4['N'], 1)} sipariş")
        with sag:
            if m3:
                st.plotly_chart(
                    stok_grafigi(m3["Q"], m3["b"], u["D"], "Model 3 (yoksatmalı)"), **genis(st.plotly_chart)
                )
                st.caption(
                    f"Çevrim süresi: {tr_say(m3['T_gun'], 1)} gün · Stoklu süre: {tr_say(m3['t1_gun'], 1)} gün · "
                    f"Yoksatma süresi: {tr_say(m3['t2_gun'], 1)} gün"
                )
            else:
                st.info("Bu ürün için sonradan karşılama ekonomik olmadığından Model 3 grafiği çizilemez.")

    # ------------------------------------------
    # SEKME: TALEP DUYARLILIĞI
    # ------------------------------------------
    with tab_talep:
        st.caption(
            "Yıllık talep (D) 0,25 katından 3 katına değiştirilerek iki politikanın maliyeti ve sonradan karşılamanın "
            "sağladığı tasarruf gösterilir. Eğriler yuvarlamasız (sürekli) değerlerle çizilir."
        )
        xs, k4s, k3s, ts = [], [], [], []
        for k in range(40):
            r = 0.25 + 2.75 * k / 39
            u2 = dict(u, D=u["D"] * r)
            t = hesapla(u2, yuvarla=False)
            xs.append(u2["D"])
            k4s.append(t["m4"]["K_degisken"])
            k3s.append(t["m3"]["K_degisken"] if t["m3"] else None)
            ts.append(ozet(t)["tasarruf_yuzde"])

        sol, sag = st.columns(2)
        with sol:
            fig = go.Figure()
            fig.add_trace(go.Scatter(x=xs, y=k4s, name="Model 4", line=dict(color=ACIK_MAVI, width=2.5)))
            fig.add_trace(go.Scatter(x=xs, y=k3s, name="Model 3", line=dict(color=MAVI, width=2.5)))
            fig.add_vline(x=u["D"], line_dash="dot", line_color=GRI, annotation_text="Mevcut D")
            duzen(fig, "Talebe göre yıllık maliyet (satın alma hariç)", "Yıllık talep (adet/yıl)", f"{pb} / yıl")
            st.plotly_chart(fig, **genis(st.plotly_chart))
        with sag:
            fig = go.Figure()
            fig.add_trace(
                go.Scatter(
                    x=xs,
                    y=ts,
                    name="Tasarruf (%)",
                    line=dict(color=KIRMIZI, width=2.5),
                    hovertemplate="D: %{x:,.0f}<br>Tasarruf: %{y:.2f}%<extra></extra>",
                )
            )
            fig.add_vline(x=u["D"], line_dash="dot", line_color=GRI, annotation_text="Mevcut D")
            duzen(fig, "Talebe göre tasarruf oranı", "Yıllık talep (adet/yıl)", "Tasarruf (%)")
            st.plotly_chart(fig, **genis(st.plotly_chart))

        st.info(
            "Talep büyüdükçe iki politikanın da maliyeti artar. Hangi politikanın daha ekonomik olduğunu ise asıl olarak "
            "π̂/h oranı, π ve ek maliyetler belirler. Bu yüzden talep, tasarrufun TL cinsinden büyüklüğünü etkiler "
            "ancak karar çoğu zaman değişmez."
        )


# ==========================================
# SAYFA: PORTFÖY KARŞILAŞTIRMA
# ==========================================
def sayfa_portfoy():
    tema()
    hero(
        "Portföy Karşılaştırma",
        "Tanımlı tüm ürünleri tek ekranda karşılaştırın: hangi ürünlerde sonradan karşılama yapmak mantıklı, "
        "toplam ne kadar tasarruf sağlanıyor?",
    )

    urunler, uyarilar = urunleri_oku()
    urun_yoksa_dur(urunler, uyarilar)
    pb = para_birimi()

    satirlar = []
    for u in urunler:
        s = hesapla(u)
        oz = ozet(s)
        m3, m4 = s["m3"], s["m4"]
        secili = m3 if oz["oner"] == "Model 3" else m4
        satirlar.append(
            {
                "ad": u["ad"],
                "D": u["D"],
                "oran": u["pi_hat"] / u["h"],
                "oner": oz["oner"],
                "K4": m4["K"],
                "K3": m3["K"] if m3 else None,
                "tasarruf": oz["tasarruf"],
                "yuzde": oz["tasarruf_yuzde"],
                "Q": secili["Q"],
                "b": secili["b"],
                "K_oneri": secili["K"],
            }
        )

    n3 = sum(1 for r in satirlar if r["oner"] == "Model 3")
    toplam_tasarruf = sum(r["tasarruf"] for r in satirlar)
    toplam_k4 = sum(r["K4"] for r in satirlar)
    toplam_oneri = sum(r["K_oneri"] for r in satirlar)

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Ürün Sayısı", f"{len(satirlar)}")
    c2.metric("Sonradan Karşılama Önerilen", f"{n3} / {len(satirlar)}")
    c3.metric("Toplam Yıllık Tasarruf", f"{tr_say(toplam_tasarruf)} {pb}")
    c4.metric("Önerilen Politikalarla Toplam Maliyet", f"{tr_say(toplam_oneri)} {pb}", help=f"Tüm ürünler Model 4 ile yönetilseydi: {tr_say(toplam_k4)} {pb}")

    bolum("Ürün Bazında Sonuçlar")
    df = pd.DataFrame(
        {
            "Ürün": [r["ad"] for r in satirlar],
            "Yıllık Talep (D)": [r["D"] for r in satirlar],
            "Önerilen Politika": [r["oner"] for r in satirlar],
            f"Model 4 Maliyeti ({pb})": [r["K4"] for r in satirlar],
            f"Model 3 Maliyeti ({pb})": [r["K3"] if r["K3"] is not None else float("nan") for r in satirlar],
            f"Tasarruf ({pb})": [r["tasarruf"] for r in satirlar],
            "Tasarruf (%)": [r["yuzde"] for r in satirlar],
            "Q* (öneri)": [r["Q"] for r in satirlar],
            "b* (öneri)": [r["b"] for r in satirlar],
        }
    )
    st.dataframe(
        df,
        hide_index=True,
        column_config={
            "Yıllık Talep (D)": st.column_config.NumberColumn(format="%.0f"),
            f"Model 4 Maliyeti ({pb})": st.column_config.NumberColumn(format="%.2f"),
            f"Model 3 Maliyeti ({pb})": st.column_config.NumberColumn(format="%.2f"),
            f"Tasarruf ({pb})": st.column_config.NumberColumn(format="%.2f"),
            "Tasarruf (%)": st.column_config.NumberColumn(
                format="%.2f", help="Satın alma maliyeti hariç yıllık maliyet üzerinden"
            ),
            "Q* (öneri)": st.column_config.NumberColumn(format="%.0f"),
            "b* (öneri)": st.column_config.NumberColumn(format="%.0f"),
        },
        **genis(st.dataframe),
    )
    st.caption("Model 3 maliyeti boşsa o ürün için sonradan karşılama ekonomik değildir; Model 4 uygulanmalıdır.")

    tab_k, tab_t, tab_i = st.tabs(["Maliyet Karşılaştırması", "Tasarruf Sıralaması", "Talep ve Tasarruf İlişkisi"])

    adlar = [r["ad"] for r in satirlar]

    with tab_k:
        fig = go.Figure()
        fig.add_trace(
            go.Bar(
                name="Model 4 (yoksatmasız)",
                x=adlar,
                y=[r["K4"] for r in satirlar],
                marker_color=ACIK_MAVI,
                hovertemplate=f"%{{x}}<br>Model 4: %{{y:,.2f}} {pb}<extra></extra>",
            )
        )
        fig.add_trace(
            go.Bar(
                name="Model 3 (yoksatmalı)",
                x=adlar,
                y=[r["K3"] for r in satirlar],
                marker_color=MAVI,
                hovertemplate=f"%{{x}}<br>Model 3: %{{y:,.2f}} {pb}<extra></extra>",
            )
        )
        fig.update_layout(barmode="group")
        duzen(fig, "Ürün bazında toplam yıllık maliyet", None, f"{pb} / yıl", 440)
        st.plotly_chart(fig, **genis(st.plotly_chart))

    with tab_t:
        sirali = sorted(satirlar, key=lambda r: r["tasarruf"])
        fig = go.Figure(
            go.Bar(
                x=[r["tasarruf"] for r in sirali],
                y=[r["ad"] for r in sirali],
                orientation="h",
                marker_color=[MAVI if r["oner"] == "Model 3" else GRI for r in sirali],
                text=[
                    f"{tr_say(r['tasarruf'])} {pb} (%{tr_say(r['yuzde'], 1)})" if r["oner"] == "Model 3" else "Model 4 önerilir"
                    for r in sirali
                ],
                textposition="outside",
                hovertemplate=f"%{{y}}<br>Tasarruf: %{{x:,.2f}} {pb}<extra></extra>",
            )
        )
        duzen(fig, "Sonradan karşılamanın sağladığı yıllık tasarruf", f"Tasarruf ({pb} / yıl)", None, 120 + 60 * len(sirali))
        fig.update_xaxes(range=[0, max(r["tasarruf"] for r in satirlar) * 1.35 + 1e-9])
        st.plotly_chart(fig, **genis(st.plotly_chart))
        st.caption("Mavi: sonradan karşılama önerilen ürünler · Gri: yoksatmasız politika (Model 4) önerilen ürünler")

    with tab_i:
        st.caption(
            "Soldaki grafik tüketim miktarının tasarruf oranını belirleyip belirlemediğini, sağdaki grafik ise bekletme "
            "maliyetinin stok maliyetine oranının (π̂/h) etkisini gösterir."
        )
        renkler = [MAVI if r["oner"] == "Model 3" else GRI for r in satirlar]
        sol, sag = st.columns(2)
        with sol:
            fig = go.Figure(
                go.Scatter(
                    x=[r["D"] for r in satirlar],
                    y=[r["yuzde"] for r in satirlar],
                    mode="markers+text",
                    text=adlar,
                    textposition="top center",
                    marker=dict(size=13, color=renkler),
                    hovertemplate="%{text}<br>D: %{x:,.0f}<br>Tasarruf: %{y:.2f}%<extra></extra>",
                )
            )
            duzen(fig, "Yıllık talep ve tasarruf oranı", "Yıllık talep (adet/yıl)", "Tasarruf (%)")
            st.plotly_chart(fig, **genis(st.plotly_chart))
        with sag:
            fig = go.Figure(
                go.Scatter(
                    x=[r["oran"] for r in satirlar],
                    y=[r["yuzde"] for r in satirlar],
                    mode="markers+text",
                    text=adlar,
                    textposition="top center",
                    marker=dict(size=13, color=renkler),
                    hovertemplate="%{text}<br>π̂/h: %{x:.2f}<br>Tasarruf: %{y:.2f}%<extra></extra>",
                )
            )
            duzen(fig, "Bekletme/stok maliyeti oranı ve tasarruf oranı", "π̂ / h", "Tasarruf (%)")
            st.plotly_chart(fig, **genis(st.plotly_chart))


# ==========================================
# SAYFA: BAŞABAŞ ANALIZI
# ==========================================
def sayfa_basabas():
    tema()
    hero(
        "Başabaş Analizi",
        "Bir maliyet parametresini değiştirdikçe sonradan karşılamanın avantajı nasıl değişiyor? Politikanın hangi "
        "değerde değişmesi gerektiğini görün.",
    )

    urunler, uyarilar = urunleri_oku()
    urun_yoksa_dur(urunler, uyarilar)
    pb = para_birimi()

    secim = st.selectbox("Ürün", range(len(urunler)), format_func=lambda i: urunler[i]["ad"])
    u = urunler[secim]

    PARAMETRELER = {
        "Zamandan bağımsız bekletme maliyeti (π)": ("pi", "π", f"{pb}/adet", 0.0),
        "Zamana bağlı bekletme maliyeti (π̂)": ("pi_hat", "π̂", f"{pb}/adet-yıl", 0.01),
        "Stokta bulundurma maliyeti (h)": ("h", "h", f"{pb}/adet-yıl", 0.01),
        "Ek depolama maliyeti (g)": ("g", "g", f"{pb}/adet-yıl", 0.0),
    }
    etiket = st.radio("Değiştirilecek parametre", list(PARAMETRELER), horizontal=True)
    anahtar, sembol, birim, alt = PARAMETRELER[etiket]
    mevcut = u[anahtar]

    a_t = u["A"] + u["A_ek"]
    if anahtar == "pi":
        onerilen_ust = max(2 * math.sqrt(2 * a_t * (u["h"] + u["g"] + u["pi_hat"]) / u["D"]), 1.5 * mevcut, 0.1)
    elif anahtar == "pi_hat":
        onerilen_ust = max(5 * mevcut, 5 * u["h"])
    elif anahtar == "h":
        onerilen_ust = max(3 * mevcut, 1.0)
    else:
        onerilen_ust = max(3 * mevcut, u["h"], 1.0)

    k1, k2 = st.columns(2)
    with k1:
        ust = st.number_input(
            f"Grafik üst sınırı ({sembol}) [{birim}]",
            min_value=float(alt) + 0.01,
            value=float(round(onerilen_ust, 2)),
            step=max(0.1, round(onerilen_ust / 20, 2)),
            key=f"ust_{secim}_{anahtar}",
        )
    with k2:
        esik = st.slider(
            "Anlamlı tasarruf eşiği (%)",
            min_value=0.0,
            max_value=10.0,
            value=1.0,
            step=0.1,
            help="Sonradan karşılamanın tasarrufu bu oranın altına düşerse avantajı yok sayılır.",
        )

    # --- Hesaplama (yuvarlamasız, sürekli değerler) ---
    N = 120
    xs = [alt + (ust - alt) * k / (N - 1) for k in range(N)]
    k4s, k3s, ys = [], [], []
    for x in xs:
        u2 = dict(u)
        u2[anahtar] = x
        t = hesapla(u2, yuvarla=False)
        k4s.append(t["m4"]["K"])
        k3s.append(t["m3"]["K"] if t["m3"] else None)
        ys.append(ozet(t)["tasarruf_yuzde"])

    # --- Eşik geçiş noktası ---
    ok = [y >= esik for y in ys]
    sinir = None
    for i in range(1, N):
        if ok[i] != ok[0]:
            y0, y1 = ys[i - 1], ys[i]
            sinir = xs[i] if y1 == y0 else xs[i - 1] + (esik - y0) / (y1 - y0) * (xs[i] - xs[i - 1])
            sinir = min(max(sinir, xs[i - 1]), xs[i])
            break

    bolum("Sonuç")
    mevcut_s = hesapla(u)
    mevcut_oz = ozet(mevcut_s)
    c1, c2, c3 = st.columns(3)
    c1.metric(f"Mevcut {sembol}", f"{tr_say(mevcut)} {birim}")
    c2.metric("Mevcut Politika Önerisi", mevcut_oz["oner"])
    c3.metric(
        f"{sembol} Başabaş Değeri",
        f"≈ {tr_say(sinir)} {birim}" if sinir is not None else "Aralıkta yok",
    )

    if sinir is not None and ok[0]:
        st.info(
            f"**{u['ad']}** için {sembol} yaklaşık **{tr_say(sinir)} {birim}** değerine ulaştığında sonradan karşılamanın "
            f"tasarrufu %{tr_say(esik, 1)}'in altına düşer. Bu noktadan sonra yoksatmasız politika (Model 4) daha mantıklıdır."
        )
    elif sinir is not None:
        st.info(
            f"**{u['ad']}** için {sembol} yaklaşık **{tr_say(sinir)} {birim}** değerini aştığında sonradan karşılamanın "
            f"tasarrufu %{tr_say(esik, 1)}'in üzerine çıkar ve sonradan karşılama anlamlı hale gelir."
        )
    elif ok[0]:
        st.info(
            f"Seçilen aralığın tamamında sonradan karşılamanın tasarrufu %{tr_say(esik, 1)}'in üzerindedir. "
            "Daha geniş bir aralık için grafik üst sınırını artırabilirsiniz."
        )
    else:
        st.info(
            f"Seçilen aralığın tamamında sonradan karşılamanın tasarrufu %{tr_say(esik, 1)}'in altındadır; "
            "yoksatmasız politika (Model 4) yeterlidir."
        )

    # --- Grafikler ---
    sol, sag = st.columns(2)
    with sol:
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=xs, y=k4s, name="Model 4 (yoksatmasız)", line=dict(color=ACIK_MAVI, width=2.5)))
        fig.add_trace(go.Scatter(x=xs, y=k3s, name="Model 3 (yoksatmalı)", line=dict(color=MAVI, width=2.5)))
        fig.add_vline(x=mevcut, line_dash="dot", line_color=GRI, annotation_text="Mevcut değer")
        if sinir is not None:
            fig.add_vline(x=sinir, line_dash="dash", line_color=KIRMIZI, annotation_text="Başabaş")
        duzen(fig, f"{sembol} değerine göre toplam yıllık maliyet", f"{sembol} [{birim}]", f"{pb} / yıl")
        st.plotly_chart(fig, **genis(st.plotly_chart))
    with sag:
        fig = go.Figure()
        fig.add_trace(
            go.Scatter(
                x=xs,
                y=ys,
                name="Tasarruf (%)",
                line=dict(color=KIRMIZI, width=2.5),
                hovertemplate=f"{sembol}: %{{x:.2f}}<br>Tasarruf: %{{y:.2f}}%<extra></extra>",
            )
        )
        fig.add_hline(y=esik, line_dash="dash", line_color=GRI, annotation_text="Eşik")
        fig.add_vline(x=mevcut, line_dash="dot", line_color=GRI, annotation_text="Mevcut değer")
        if sinir is not None:
            fig.add_vline(x=sinir, line_dash="dash", line_color=KIRMIZI, annotation_text="Başabaş")
        duzen(fig, f"{sembol} değerine göre sonradan karşılama tasarrufu", f"{sembol} [{birim}]", "Tasarruf (%)")
        st.plotly_chart(fig, **genis(st.plotly_chart))

    st.caption(
        "Eğriler yuvarlamasız (sürekli) değerlerle çizilir. Model 3 çizgisi kesiliyorsa o aralıkta sonradan karşılama "
        "ekonomik değildir. Tasarruf oranı, satın alma maliyeti hariç yıllık maliyet üzerinden hesaplanır."
    )


# ==========================================
# SAYFA: RAPOR
# ==========================================
def sayfa_rapor():
    tema()
    hero(
        "Portföy Raporu",
        "Tanımlı tüm ürünler için politika önerilerini ve maliyet analizini resmi rapor olarak indirin.",
    )

    urunler, uyarilar = urunleri_oku()
    urun_yoksa_dur(urunler, uyarilar)
    pb = para_birimi()


    def rapor_zamani():
        try:
            from zoneinfo import ZoneInfo

            return datetime.now(ZoneInfo("Europe/Istanbul"))
        except Exception:
            return datetime.now()


    satirlar = []
    for u in urunler:
        s = hesapla(u)
        oz = ozet(s)
        m3, m4 = s["m3"], s["m4"]
        satirlar.append(
            {
                "u": u,
                "oner": oz["oner"],
                "m3": m3,
                "m4": m4,
                "tasarruf": oz["tasarruf"],
                "yuzde": oz["tasarruf_yuzde"],
                "neden": "" if oz["oner"] == "Model 3" else neden_metni(s),
            }
        )

    toplam_tasarruf = sum(r["tasarruf"] for r in satirlar)
    n3 = sum(1 for r in satirlar if r["oner"] == "Model 3")
    toplam_oneri = sum((r["m3"] if r["oner"] == "Model 3" else r["m4"])["K"] for r in satirlar)

    simdi = rapor_zamani()
    rapor_no = f"PRT-{simdi:%Y%m%d-%H%M%S}"
    dosya_tabani = f"portfoy_raporu_{simdi:%Y%m%d_%H%M}"

    # ------------------------------------------
    # TXT RAPOR
    # ------------------------------------------
    G = 80
    kalin, ince = "=" * G, "-" * G
    L = [
        kalin,
        "PERAKENDECİ STOK MODELLERİ BİLGİ SİSTEMİ".center(G),
        "ÜRÜN PORTFÖYÜ POLİTİKA VE MALİYET RAPORU".center(G),
        kalin,
        f" Rapor No            : {rapor_no}",
        f" Düzenlenme Tarihi   : {simdi:%d.%m.%Y %H:%M}",
        f" Para Birimi         : {PARA_BIRIMLERI[pb][1]}",
        f" Ürün Sayısı         : {len(satirlar)}",
        "",
        "1. GENEL ÖZET",
        ince,
        f" Sonradan karşılama önerilen ürün sayısı : {n3} / {len(satirlar)}",
        f" Toplam yıllık tasarruf                  : {tr_say(toplam_tasarruf)} {pb}",
        f" Önerilen politikalarla toplam maliyet   : {tr_say(toplam_oneri)} {pb}",
        "",
        "2. ÜRÜN BAZINDA SONUÇLAR",
        ince,
    ]
    for i, r in enumerate(satirlar, 1):
        u, m3, m4 = r["u"], r["m3"], r["m4"]
        L.append(f" {i}. {u['ad']}")
        L.append(f"    Parametreler : D={tr_say(u['D'], 0)}, A={tr_say(u['A'])}, h={tr_say(u['h'])}, "
                 f"π̂={tr_say(u['pi_hat'])}, π={tr_say(u['pi'])}, A_ek={tr_say(u['A_ek'])}, g={tr_say(u['g'])}")
        L.append(f"    Öneri        : {r['oner']}")
        L.append(f"    Model 4      : Q*={tr_say(m4['Q'], 0)} adet, maliyet={tr_say(m4['K'])} {pb}/yıl")
        if m3:
            L.append(
                f"    Model 3      : Q*={tr_say(m3['Q'], 0)} adet, b*={tr_say(m3['b'], 0)} adet, "
                f"maliyet={tr_say(m3['K'])} {pb}/yıl"
            )
            L.append(f"    Tasarruf     : {tr_say(r['tasarruf'])} {pb}/yıl (%{tr_say(r['yuzde'], 1)})")
        else:
            L.append("    Model 3      : Uygulanamaz")
        if r["neden"]:
            L.append(f"    Gerekçe      : {r['neden']}")
        L.append("")
    L += [
        "3. NOTLAR",
        ince,
        " 1. Hesaplamalar yıl 365 gün esas alınarak yapılmıştır; talebin sabit ve önceden bilindiği,",
        "    siparişlerin verildiği anda teslim alındığı varsayılmıştır.",
        " 2. Q* ve b* en yakın tam sayıya yuvarlanmış, maliyetler bu değerler üzerinden hesaplanmıştır.",
        " 3. Tasarruf oranı, satın alma maliyeti hariç yıllık maliyet üzerinden hesaplanmıştır.",
        " 4. Bu rapor karar destek amacıyla otomatik üretilmiştir; girdilerin doğruluğu teyit edilmelidir.",
        "",
        kalin,
    ]
    txt_icerik = "\n".join(L).replace("\n", "\r\n") + "\r\n"

    # ------------------------------------------
    # CSV RAPOR (Excel - Türkçe uyumlu)
    # ------------------------------------------
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";", lineterminator="\r\n")
    w.writerow(["PERAKENDECİ STOK MODELLERİ BİLGİ SİSTEMİ - ÜRÜN PORTFÖYÜ RAPORU"])
    w.writerow(["Rapor No", rapor_no])
    w.writerow(["Düzenlenme Tarihi", f"{simdi:%d.%m.%Y %H:%M}"])
    w.writerow(["Para Birimi", pb])
    w.writerow([])
    w.writerow(
        [
            "Ürün",
            "Yıllık Talep (D)",
            "Sipariş Maliyeti (A)",
            "Stok Maliyeti (h)",
            "Bekletme Maliyeti (π̂)",
            "Sabit Bekletme (π)",
            "Ek Sipariş (A_ek)",
            "Ek Depolama (g)",
            "Önerilen Politika",
            "Model 4 Q*",
            f"Model 4 Maliyet ({pb}/yıl)",
            "Model 3 Q*",
            "Model 3 b*",
            f"Model 3 Maliyet ({pb}/yıl)",
            f"Tasarruf ({pb}/yıl)",
            "Tasarruf (%)",
            "Gerekçe",
        ]
    )
    for r in satirlar:
        u, m3, m4 = r["u"], r["m3"], r["m4"]
        w.writerow(
            [
                u["ad"],
                tr_say(u["D"], 2, binlik=False),
                tr_say(u["A"], 2, binlik=False),
                tr_say(u["h"], 2, binlik=False),
                tr_say(u["pi_hat"], 2, binlik=False),
                tr_say(u["pi"], 2, binlik=False),
                tr_say(u["A_ek"], 2, binlik=False),
                tr_say(u["g"], 2, binlik=False),
                r["oner"],
                tr_say(m4["Q"], 0, binlik=False),
                tr_say(m4["K"], 2, binlik=False),
                tr_say(m3["Q"], 0, binlik=False) if m3 else "",
                tr_say(m3["b"], 0, binlik=False) if m3 else "",
                tr_say(m3["K"], 2, binlik=False) if m3 else "",
                tr_say(r["tasarruf"], 2, binlik=False),
                tr_say(r["yuzde"], 1, binlik=False),
                r["neden"],
            ]
        )
    w.writerow([])
    w.writerow(["TOPLAM TASARRUF", tr_say(toplam_tasarruf, 2, binlik=False)])
    csv_icerik = buf.getvalue()

    # ------------------------------------------
    # EKRAN
    # ------------------------------------------
    c1, c2, c3 = st.columns(3)
    c1.metric("Ürün Sayısı", f"{len(satirlar)}")
    c2.metric("Sonradan Karşılama Önerilen", f"{n3} / {len(satirlar)}")
    c3.metric("Toplam Yıllık Tasarruf", f"{tr_say(toplam_tasarruf)} {pb}")

    bolum("Raporu İndir")
    st.caption("CSV dosyası Excel'de doğrudan açılır (noktalı virgül ayraçlı, Türkçe sayı biçimli).")
    r1, r2 = st.columns(2)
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
            "Ürün Tablosunu İndir (.csv · Excel)",
            data=csv_icerik.encode("utf-8-sig"),
            file_name=f"{dosya_tabani}.csv",
            mime="text/csv",
            **genis(st.download_button),
        )


# ==========================================
# SAYFA YÖNLENDİRMESİ
# ==========================================
sayfa_listesi = [
    st.Page(sayfa_hesaplayici, title="Hesaplayıcı", icon="🧮", url_path="hesaplayici", default=True),
    st.Page(sayfa_urun_tanimlama, title="Ürün Tanımlama", icon="📋", url_path="urun-tanimlama"),
    st.Page(sayfa_urun_analizi, title="Ürün Analizi", icon="🔍", url_path="urun-analizi"),
    st.Page(sayfa_portfoy, title="Portföy Karşılaştırma", icon="📊", url_path="portfoy"),
    st.Page(sayfa_basabas, title="Başabaş Analizi", icon="⚖️", url_path="basabas"),
    st.Page(sayfa_rapor, title="Rapor", icon="📄", url_path="rapor"),
]
st.navigation(sayfa_listesi).run()
